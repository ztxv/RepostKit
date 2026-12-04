"""Telegram I/O for media: cards, file delivery, job progress messages and reminders.

Implements the download pipeline's ``JobObserver`` and the reminder sender, so the core
services never import aiogram.
"""

from __future__ import annotations

import contextlib
import logging
import time
from dataclasses import dataclass
from pathlib import Path

from aiogram import Bot
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramBadRequest,
    TelegramNetworkError,
    TelegramRetryAfter,
    TelegramServerError,
)
from aiogram.types import (
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaVideo,
    Message,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.bot.automation_views import (
    attention_text,
    per_item_keyboard,
    schedule_line,
    scheduled_text,
    upcoming_text,
)
from app.bot.callbacks import CTX_REVIEW, CTX_VIEW, Act
from app.bot.cards import (
    card_keyboard,
    card_text,
    duplicate_view,
    job_failed_view,
    job_status_text,
    reminder_keyboard,
    reminder_text,
    source_label,
)
from app.bot.miniapp import add_open_row, miniapp_mode
from app.bot.publishing_views import progress_text, result_view
from app.context import AppContext
from app.database.models import (
    Job,
    MediaItem,
    MediaStatus,
    Publication,
    PublicationStatus,
    PublishSchedule,
)
from app.downloaders import creator_handle
from app.services.queue import DeliveryError
from app.services.settings import NOTIFY, OFF
from app.services.storage import StorageError
from app.utils.text import esc, fmt_size

log = logging.getLogger(__name__)

PROGRESS_EDIT_INTERVAL = 3.0


@dataclass
class VideoSource:
    file_id: str | None = None
    path: Path | None = None
    variant: str = "original"  # "original" | "preview"

    def input(self) -> str | FSInputFile:
        if self.file_id:
            return self.file_id
        assert self.path is not None
        return FSInputFile(self.path, filename=f"repostkit{self.path.suffix}")


# Outcomes of ``Presenter.deliver_video``.
DELIVERY_ORIGINAL = "original"  # the original file was delivered
DELIVERY_PREVIEW = "preview"  # original over the upload limit → labelled preview delivered
DELIVERY_TOO_LARGE = "too_large"  # original over the limit and no preview: nothing sent
DELIVERY_MISSING = "missing"  # the original file is missing from storage
DELIVERY_DELETED = "deleted"  # files were discarded / cleaned up by retention


@dataclass(frozen=True)
class VideoDelivery:
    outcome: str
    status: str  # short human status ("Original sent")
    as_video: bool = False  # True: playable Telegram video; False: sent as a file
    detail: str | None = None

    @property
    def sent(self) -> bool:
        return self.outcome in (DELIVERY_ORIGINAL, DELIVERY_PREVIEW)


def is_media_message(message: Message) -> bool:
    return bool(message.video or message.animation or message.document or message.photo)


def _not_modified(exc: TelegramBadRequest) -> bool:
    return "message is not modified" in str(exc).lower()


class Presenter:
    def __init__(self, bot: Bot, app: AppContext) -> None:
        self.bot = bot
        self.app = app
        self._last_edit: dict[int, tuple[float, str]] = {}

    # ---- helpers -----------------------------------------------------------------------

    @property
    def tz(self):  # type: ignore[no-untyped-def]
        return self.app.settings.current.tz

    def mode(self, key: str) -> str:
        return self.app.settings.current.notify_mode(key)

    def silent(self, key: str) -> bool:
        return self.mode(key) != NOTIFY

    async def tag(
        self,
        message: Message | bool | None,
        kind: str,
        *,
        media_id: int | None = None,
        job_id: int | None = None,
    ) -> None:
        """Classify a message for optional chat cleanup (never affects delivery)."""
        if not isinstance(message, Message):
            return
        try:
            await self.app.chat.track(
                message.chat.id, message.message_id, kind, media_id=media_id, job_id=job_id
            )
        except Exception:
            log.debug("Could not tag message", exc_info=True)

    async def send_temp(self, chat_id: int, text: str, **kwargs) -> Message:  # type: ignore[no-untyped-def]
        """A short-lived notice (auto-removed if the owner enabled it)."""
        msg = await self.bot.send_message(chat_id, text, **kwargs)
        await self.tag(msg, "temp")
        return msg

    def _path(self, rel: str | None) -> Path | None:
        if not rel:
            return None
        try:
            path = self.app.storage.resolve(rel)
        except StorageError:
            log.error("Refusing unsafe stored path %r", rel)
            return None
        return path if path.is_file() else None

    def card_source(self, item: MediaItem) -> VideoSource | None:
        if item.files_deleted:
            return None
        preview = self._path(item.preview_path)
        if item.tg_card_file_id:
            return VideoSource(
                file_id=item.tg_card_file_id, variant="preview" if preview else "original"
            )
        if preview:
            return VideoSource(path=preview, variant="preview")
        original = self._path(item.original_path)
        if original and not item.preview_note and (item.file_size or 0) <= self.app.upload_limit:
            return VideoSource(path=original, variant="original")
        return None

    async def review_position(self, item: MediaItem) -> tuple[int, int] | None:
        ids = await self.app.repos.media.pending_ids()
        if item.id in ids:
            return ids.index(item.id), len(ids)
        return None

    async def render_card(
        self, item: MediaItem, ctx: str, header: str | None = None, note: str | None = None
    ) -> tuple[str, InlineKeyboardMarkup]:
        review = await self.review_position(item) if ctx == CTX_REVIEW else None
        if ctx == CTX_REVIEW and review is None:
            ctx = CTX_VIEW  # no longer pending: show a normal card
        pub = await self.app.repos.publications.latest_for(item.id)
        sched = await self.app.repos.schedules.open_for(item.id)
        auto_line = schedule_line(sched, self.tz, self.app.automation.paused)
        text = card_text(
            item,
            tz=self.tz,
            upload_limit=self.app.upload_limit,
            header=header,
            note=note,
            pub=pub,
            auto_line=auto_line,
        )
        kb = card_keyboard(
            item, ctx, review, ig=self.app.publishing.configured, pub=pub, sched=sched
        )
        if miniapp_mode(self.app):
            kb = add_open_row(self.app, kb, media_id=item.id)
        return text, kb

    def _video_kwargs(self, item: MediaItem, source: VideoSource) -> dict:
        kwargs: dict = {"supports_streaming": True}
        if (source.variant == "original" or not item.preview_path) and item.width and item.height:
            kwargs.update(width=item.width, height=item.height)
        if item.duration:
            kwargs["duration"] = round(item.duration)
        thumb = self._path(item.thumbnail_path)
        if thumb and not source.file_id:
            kwargs["thumbnail"] = FSInputFile(thumb)
        return kwargs

    async def _remember_card_file(self, item: MediaItem, message: Message | bool) -> None:
        if isinstance(message, Message):
            media = message.video or message.animation or message.document
            if media and media.file_id != item.tg_card_file_id:
                await self.app.repos.media.set_card_file_id(item.id, media.file_id)

    # ---- screens -----------------------------------------------------------------------

    async def show_text(
        self, message: Message, text: str, kb: InlineKeyboardMarkup | None
    ) -> Message:
        """Replace the current screen with a text screen (edit in place when possible)."""
        if message.text is not None:
            try:
                result = await message.edit_text(text, reply_markup=kb)
                return result if isinstance(result, Message) else message
            except TelegramBadRequest as exc:
                if _not_modified(exc):
                    return message
                log.debug("edit_text failed, sending new message: %s", exc)
        return await self.bot.send_message(message.chat.id, text, reply_markup=kb)

    async def send_card(
        self,
        chat_id: int,
        item: MediaItem,
        ctx: str = CTX_VIEW,
        *,
        header: str | None = None,
        note: str | None = None,
        text: str | None = None,
        kb: InlineKeyboardMarkup | None = None,
        silent: bool = False,
    ) -> Message:
        if text is None or kb is None:
            t, k = await self.render_card(item, ctx, header, note)
            text, kb = text or t, kb or k
        quiet = {"disable_notification": True} if silent else {}
        source = self.card_source(item)
        if source is None:
            msg = await self.bot.send_message(chat_id, text, reply_markup=kb, **quiet)
            await self.tag(msg, "card", media_id=item.id)
            return msg
        try:
            msg = await self.bot.send_video(
                chat_id,
                source.input(),
                caption=text,
                reply_markup=kb,
                **quiet,
                **self._video_kwargs(item, source),
            )
        except TelegramBadRequest as exc:
            if source.file_id:
                # Stale file_id (e.g. bot token changed): forget it and upload again.
                log.info("Cached file id rejected for #%s (%s); re-uploading", item.id, exc)
                await self.app.repos.media.set_card_file_id(item.id, None)
                item = await self.app.repos.media.require(item.id)
                return await self.send_card(chat_id, item, ctx, text=text, kb=kb, silent=silent)
            log.warning("Sending video for #%s failed (%s); sending text card", item.id, exc)
            msg = await self.bot.send_message(chat_id, text, reply_markup=kb, **quiet)
            await self.tag(msg, "card", media_id=item.id)
            return msg
        await self._remember_card_file(item, msg)
        await self.tag(msg, "card", media_id=item.id)
        return msg

    async def show_card(
        self,
        message: Message,
        item: MediaItem,
        ctx: str,
        *,
        same_item: bool,
        header: str | None = None,
        note: str | None = None,
        text: str | None = None,
        kb: InlineKeyboardMarkup | None = None,
    ) -> Message:
        """Show ``item`` in place of ``message`` with minimal chat clutter."""
        if text is None or kb is None:
            t, k = await self.render_card(item, ctx, header, note)
            text, kb = text or t, kb or k
        source = self.card_source(item)
        chat_id = message.chat.id
        media_msg = is_media_message(message)

        if media_msg and same_item:
            try:
                result = await message.edit_caption(caption=text, reply_markup=kb)
                await self.tag(message, "card", media_id=item.id)
                return result if isinstance(result, Message) else message
            except TelegramBadRequest as exc:
                if _not_modified(exc):
                    return message
                log.debug("edit_caption failed: %s", exc)
                return await self.send_card(chat_id, item, ctx, text=text, kb=kb)

        if source is None:
            if not media_msg:
                return await self.show_text(message, text, kb)
            return await self.bot.send_message(chat_id, text, reply_markup=kb)

        if media_msg:
            try:
                media = InputMediaVideo(
                    media=source.input(),
                    caption=text,
                    parse_mode="HTML",
                    **self._video_kwargs(item, source),
                )
                result = await message.edit_media(media=media, reply_markup=kb)
                await self._remember_card_file(item, result)
                await self.tag(message, "card", media_id=item.id)
                return result if isinstance(result, Message) else message
            except TelegramBadRequest as exc:
                if _not_modified(exc):
                    return message
                log.debug("edit_media failed, sending new card: %s", exc)
                return await self.send_card(chat_id, item, ctx, text=text, kb=kb)

        new = await self.send_card(chat_id, item, ctx, text=text, kb=kb)
        with contextlib.suppress(TelegramAPIError):
            await message.delete()
        return new

    async def show_on_card(self, message: Message, text: str, kb: InlineKeyboardMarkup) -> Message:
        """Show a sub-screen (caption editor, schedule menu…) on the card message itself."""
        if is_media_message(message):
            try:
                result = await message.edit_caption(caption=text, reply_markup=kb)
                return result if isinstance(result, Message) else message
            except TelegramBadRequest as exc:
                if _not_modified(exc):
                    return message
                log.debug("edit_caption for sub-screen failed: %s", exc)
                return await self.bot.send_message(message.chat.id, text, reply_markup=kb)
        return await self.show_text(message, text, kb)

    # ---- file delivery -----------------------------------------------------------------

    async def send_original(self, chat_id: int, item: MediaItem) -> str:
        """Classic dashboard: send the video file. Returns a short status for the toast."""
        return (await self.deliver_video(chat_id, item)).status

    async def deliver_video(
        self, chat_id: int, item: MediaItem, *, explain_failures: bool = True
    ) -> VideoDelivery:
        """Deliver a video to ``chat_id`` as native Telegram media where possible.

        Shared by the classic dashboard ("Get original") and the Mini App ("Save Video"),
        so both interfaces have exactly one delivery pipeline. The original is sent as a
        playable video when Telegram can play it, as a file when it can't, and when it
        exceeds the upload limit the (clearly labelled) preview is sent instead — never
        silently presented as the original. With ``explain_failures`` the reason for a
        non-delivery is also posted in the chat (classic behaviour); the Mini App shows
        it in the app instead.
        """
        if item.files_deleted or not item.original_path:
            if explain_failures:
                await self.bot.send_message(
                    chat_id, "🗑️ This video's files were deleted from storage."
                )
            return VideoDelivery(DELIVERY_DELETED, "Files were deleted")
        original = self._path(item.original_path)
        if original is None:
            if explain_failures:
                await self.bot.send_message(
                    chat_id,
                    f"⚠️ The original file for video #{item.id} is missing from storage "
                    f"(<code>{esc(item.original_path)}</code>).",
                )
            return VideoDelivery(DELIVERY_MISSING, "Original file missing")
        size = original.stat().st_size
        handle = creator_handle(item.platform, item.creator)
        label = f"{source_label(item)} · {esc(handle) if handle else ''}"

        if size <= self.app.upload_limit:
            caption = f"📥 <b>Original</b> · {label} · {fmt_size(size)}"
            playable_original = not item.preview_path and not item.preview_note
            if item.tg_original_file_id:
                with contextlib.suppress(TelegramBadRequest):
                    sent = await self.bot.send_document(
                        chat_id, item.tg_original_file_id, caption=caption
                    )
                    await self.tag(sent, "file", media_id=item.id)
                    return VideoDelivery(DELIVERY_ORIGINAL, "Original sent", as_video=False)
                await self.app.repos.media.set_original_file_id(item.id, None)
            if playable_original:
                source = (
                    VideoSource(file_id=item.tg_card_file_id)
                    if item.tg_card_file_id
                    else VideoSource(path=original)
                )
                try:
                    msg = await self.bot.send_video(
                        chat_id,
                        source.input(),
                        caption=caption,
                        **self._video_kwargs(item, source),
                    )
                except TelegramBadRequest:
                    msg = await self.bot.send_video(
                        chat_id,
                        FSInputFile(original, filename=f"repostkit{original.suffix}"),
                        caption=caption,
                        supports_streaming=True,
                    )
                await self._remember_card_file(item, msg)
                await self.tag(msg, "file", media_id=item.id)
                return VideoDelivery(DELIVERY_ORIGINAL, "Original sent", as_video=True)
            msg = await self.bot.send_document(
                chat_id,
                FSInputFile(original, filename=f"repostkit-{item.id}{original.suffix}"),
                caption=caption,
            )
            if msg.document:
                await self.app.repos.media.set_original_file_id(item.id, msg.document.file_id)
            await self.tag(msg, "file", media_id=item.id)
            return VideoDelivery(DELIVERY_ORIGINAL, "Original sent", as_video=False)

        limit_mb = self.app.upload_limit // (1024 * 1024)
        explanation = (
            f"The original ({fmt_size(size)}) exceeds the {limit_mb} MB Telegram bot upload limit. "
            f"It is stored in your data folder at <code>{esc(item.original_path)}</code>.\n"
            "To receive large originals through Telegram, run a local Telegram Bot API server "
            "(see README → Large files)."
        )
        source = self.card_source(item)
        if source is not None and source.variant == "preview":
            msg = await self.bot.send_video(
                chat_id,
                source.input(),
                caption=(
                    f"📥 <b>Preview</b> · {label} · {fmt_size(item.preview_size)}\n\n{explanation}"
                ),
                **self._video_kwargs(item, source),
            )
            await self._remember_card_file(item, msg)
            return VideoDelivery(
                DELIVERY_PREVIEW, "Preview sent (original too large)", as_video=True
            )
        if explain_failures:
            await self.bot.send_message(chat_id, f"⚠️ {explanation}")
        return VideoDelivery(
            DELIVERY_TOO_LARGE,
            "Original too large for Telegram",
            detail=f"The original ({fmt_size(size)}) exceeds the {limit_mb} MB Telegram upload "
            "limit and no preview is available. It stays stored on your RepostKit machine.",
        )

    async def send_caption(self, chat_id: int, item: MediaItem) -> bool:
        caption = item.caption.strip()
        if not caption:
            return False
        # Plain text (no formatting) so a long-press copies exactly what will be posted.
        msg = await self.bot.send_message(chat_id, caption, parse_mode=None)
        await self.tag(msg, "file", media_id=item.id)
        return True

    # ---- JobObserver -------------------------------------------------------------------

    async def _edit_job_message(
        self, job: Job, text: str, kb: InlineKeyboardMarkup | None = None, force: bool = True
    ) -> bool:
        if not job.chat_id or not job.status_message_id:
            return False
        now = time.monotonic()
        last = self._last_edit.get(job.id)
        if last and last[1] == text:
            return True
        if not force and last and now - last[0] < PROGRESS_EDIT_INTERVAL:
            return True
        try:
            await self.bot.edit_message_text(
                text, chat_id=job.chat_id, message_id=job.status_message_id, reply_markup=kb
            )
        except TelegramBadRequest as exc:
            if _not_modified(exc):
                return True
            log.debug("Job %s status edit failed: %s", job.id, exc)
            return False
        except TelegramRetryAfter:
            return True  # skip this update; the next one will catch up
        self._last_edit[job.id] = (now, text)
        return True

    async def _deliver_job_notice(
        self,
        job: Job,
        text: str,
        kb: InlineKeyboardMarkup | None,
        mode: str = NOTIFY,
        kind: str = "bot",
    ) -> None:
        """Show a job outcome.

        Telegram never notifies for an *edited* message, so a "notify" outcome replaces the
        progress message with a new one; a "silent" outcome is edited in place.
        """
        if mode == OFF:
            if job.chat_id and job.status_message_id:
                with contextlib.suppress(TelegramAPIError):
                    await self.bot.delete_message(job.chat_id, job.status_message_id)
            return
        if mode != NOTIFY and await self._edit_job_message(job, text, kb):
            if job.chat_id and job.status_message_id:
                with contextlib.suppress(Exception):
                    await self.app.chat.track(
                        job.chat_id, job.status_message_id, kind, job_id=job.id
                    )
            return
        if job.chat_id is None:
            if not self.app.settings.current.error_notifications:
                return
            targets = list(self.app.config.owner_ids)
        else:
            targets = [job.chat_id]
        old = job.status_message_id
        for chat_id in targets:
            try:
                msg = await self.bot.send_message(
                    chat_id, text, reply_markup=kb, disable_notification=mode != NOTIFY
                )
                await self.tag(msg, kind, job_id=job.id)
                if job.chat_id == chat_id:
                    await self.app.repos.jobs.update(job.id, status_message_id=msg.message_id)
            except TelegramAPIError as exc:
                log.warning("Could not deliver job %s notice: %s", job.id, exc)
                return
        if job.chat_id and old:
            with contextlib.suppress(TelegramAPIError):
                await self.bot.delete_message(job.chat_id, old)

    async def job_updated(self, job: Job, progress: float | None) -> None:
        await self._edit_job_message(job, job_status_text(job, progress), force=progress is None)

    async def job_ready(self, job: Job, item: MediaItem) -> None:
        self._last_edit.pop(job.id, None)
        chat_id = job.chat_id or next(iter(self.app.config.owner_ids))
        try:
            await self.send_card(
                chat_id,
                item,
                CTX_VIEW,
                header="🎬 <b>Video ready</b>",
                silent=self.silent("notify_download_completed"),
            )
        except TelegramAPIError as exc:
            log.warning("Could not send card for #%s: %s", item.id, exc)
            kb = InlineKeyboardBuilder()
            kb.row(
                InlineKeyboardButton(
                    text="👁️ Open Video", callback_data=Act(a="view", id=item.id).pack()
                )
            )
            await self._deliver_job_notice(
                job,
                f"✅ <b>Video #{item.id} collected</b>, but the preview couldn't be sent "
                f"({esc(str(exc)[:200])}).",
                kb.as_markup(),
            )
            return
        if job.chat_id and job.status_message_id:
            with contextlib.suppress(TelegramAPIError):
                await self.bot.delete_message(job.chat_id, job.status_message_id)
        await self.app.chat.delete_link_message(job.chat_id, job.id)

    async def job_failed(self, job: Job) -> None:
        self._last_edit.pop(job.id, None)
        text, kb = job_failed_view(job)
        await self._deliver_job_notice(job, text, kb, self.mode("notify_download_failed"))

    async def job_duplicate(self, job: Job, existing: MediaItem | None) -> None:
        self._last_edit.pop(job.id, None)
        text, kb = duplicate_view(job, existing, self.tz)
        await self._deliver_job_notice(job, text, kb, self.mode("notify_duplicate"), kind="temp")
        await self.app.chat.delete_link_message(job.chat_id, job.id)

    # ---- reminders ---------------------------------------------------------------------

    async def send_reminder(self, item: MediaItem) -> None:
        ig = self.app.publishing.configured
        pub = await self.app.repos.publications.latest_for(item.id)
        text = reminder_text(item, self.tz, ig)
        kb = reminder_keyboard(item, ig, pub)
        if miniapp_mode(self.app):
            kb = add_open_row(self.app, kb, media_id=item.id)
        delivered = False
        last_error: Exception | None = None
        for chat_id in self.app.config.owner_ids:
            try:
                await self.send_card(
                    chat_id, item, text=text, kb=kb, silent=self.silent("notify_reminder")
                )
                delivered = True
            except (TelegramNetworkError, TelegramServerError, TelegramRetryAfter) as exc:
                last_error = exc
            except TelegramAPIError as exc:
                log.warning("Reminder for #%s to %s failed: %s", item.id, chat_id, exc)
                last_error = exc
        if not delivered:
            transient = isinstance(
                last_error, (TelegramNetworkError, TelegramServerError, TelegramRetryAfter)
            )
            raise DeliveryError(str(last_error), transient=transient)

    # ---- PublicationObserver ------------------------------------------------------------

    async def publication_updated(self, pub: Publication) -> None:
        if not pub.chat_id:
            return
        text = progress_text(pub)
        if pub.status_message_id:
            try:
                await self.bot.edit_message_text(
                    text, chat_id=pub.chat_id, message_id=pub.status_message_id
                )
                return
            except TelegramBadRequest as exc:
                if _not_modified(exc):
                    return
                log.debug("Publication %s progress edit failed: %s", pub.id, exc)
            except TelegramAPIError as exc:
                log.debug("Publication %s progress edit failed: %s", pub.id, exc)
                return
        try:
            msg = await self.bot.send_message(pub.chat_id, text, disable_notification=True)
        except TelegramAPIError as exc:
            log.warning("Could not send publishing progress: %s", exc)
            return
        await self.tag(msg, "pubstatus", media_id=pub.media_id)
        await self.app.repos.publications.update(pub.id, status_message_id=msg.message_id)

    async def publication_finished(self, pub: Publication) -> None:
        key = (
            "notify_publish_success"
            if pub.pub_status == PublicationStatus.PUBLISHED
            else "notify_publish_failed"
        )
        text, kb = result_view(pub, self.tz)
        targets = [pub.chat_id] if pub.chat_id else list(self.app.config.owner_ids)
        for chat_id in targets:
            try:
                msg = await self.bot.send_message(
                    chat_id, text, reply_markup=kb, disable_notification=self.silent(key)
                )
                await self.tag(msg, "bot", media_id=pub.media_id)
            except TelegramAPIError as exc:
                log.warning("Could not deliver publication result: %s", exc)
        if pub.chat_id and pub.status_message_id:
            with contextlib.suppress(TelegramAPIError):
                await self.bot.delete_message(pub.chat_id, pub.status_message_id)

    # ---- AutomationNotifier (V2.4) ------------------------------------------------------

    async def _auto_message(
        self, key: str, text: str, kb: InlineKeyboardMarkup | None, media_id: int
    ) -> None:
        mode = self.mode(key)
        if mode == OFF:
            return
        if kb is not None and miniapp_mode(self.app):
            kb = add_open_row(self.app, kb, media_id=media_id)
        for chat_id in self.app.config.owner_ids:
            try:
                msg = await self.bot.send_message(
                    chat_id, text, reply_markup=kb, disable_notification=mode != NOTIFY
                )
                await self.tag(msg, "bot", media_id=media_id)
            except TelegramAPIError as exc:
                log.warning("Could not deliver automation notice: %s", exc)

    async def auto_scheduled(self, sched: PublishSchedule, item: MediaItem) -> None:
        await self._auto_message(
            "notify_auto_scheduled",
            scheduled_text(item, sched, self.tz),
            per_item_keyboard(item, sched),
            item.id,
        )

    async def auto_upcoming(self, sched: PublishSchedule, item: MediaItem) -> None:
        await self._auto_message(
            "notify_auto_upcoming",
            upcoming_text(item, sched, self.tz),
            per_item_keyboard(item, sched),
            item.id,
        )

    async def auto_attention(self, sched: PublishSchedule, item: MediaItem, text: str) -> None:
        await self._auto_message(
            "notify_auto_missed",
            attention_text(item, sched, text, self.tz),
            per_item_keyboard(item, sched),
            item.id,
        )

    async def notify_owners(self, text: str) -> None:
        if not self.app.settings.current.error_notifications:
            return
        for chat_id in self.app.config.owner_ids:
            with contextlib.suppress(TelegramAPIError):
                await self.bot.send_message(chat_id, text)


def status_after_action(item: MediaItem) -> str:
    return {
        MediaStatus.APPROVED: "✅ Approved",
        MediaStatus.QUEUED: f"📅 Queued (#{item.queue_position})",
        MediaStatus.MARKED_PUBLISHED: "📤 Marked as published",
        MediaStatus.REJECTED: "🚫 Rejected",
        MediaStatus.PENDING_REVIEW: "↩️ Back in review",
        MediaStatus.DISCARDED: "🗑️ Discarded",
    }.get(item.media_status, "Done")
