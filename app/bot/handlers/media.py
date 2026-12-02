"""Media card actions: review, approve, queue, captions, scheduling, files, discard."""

from __future__ import annotations

import contextlib
import logging
from datetime import timedelta

from aiogram import F
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot.callbacks import CONTEXTS, CTX_REVIEW, CTX_VIEW, Act, Apply, Rev, Sched, XMore
from app.bot.cards import (
    caption_editor,
    discard_confirm,
    hashtag_picker,
    job_status_text,
    preset_picker,
    schedule_menu,
)
from app.bot.handlers.util import (
    delete_quietly,
    msg_of,
    safe_answer,
    show_item,
    show_review,
)
from app.bot.presenter import is_media_message, status_after_action
from app.bot.routes import Routes
from app.bot.states import Input
from app.context import AppContext
from app.database.models import InvalidTransition, MediaItem, MediaStatus
from app.database.repositories import NotFound
from app.downloaders import UnsafeUrl, UnsupportedUrl
from app.downloaders.x import status_url
from app.services.captions import VARIABLES, CaptionError
from app.services.settings import NOTIFY, OFF
from app.utils.timeutil import fmt_local, next_local_time, parse_when, tomorrow_at, utcnow

log = logging.getLogger(__name__)
router = Routes("media")

SCHEDULE_HELP = (
    "Examples: <code>18:00</code> · <code>6pm</code> · <code>tomorrow 9am</code> · "
    "<code>2026-12-24 18:00</code> · <code>+2h</code>"
)


async def _load(cb: CallbackQuery, app: AppContext, media_id: int) -> MediaItem | None:
    item = await app.repos.media.get(media_id)
    if item is None:
        await safe_answer(cb, "This video no longer exists.", alert=True)
    return item


async def _on_card(cb: CallbackQuery, app: AppContext, text: str, kb) -> None:  # type: ignore[no-untyped-def]
    msg = msg_of(cb)
    if msg is None:
        await app.presenter.bot.send_message(cb.from_user.id, text, reply_markup=kb)
    else:
        await app.presenter.show_on_card(msg, text, kb)


async def _after_change(
    cb: CallbackQuery,
    app: AppContext,
    item: MediaItem,
    ctx: str,
    toast: str,
    review_pos: int | None,
) -> None:
    """Re-render after a state change; in review mode advance to the next pending video."""
    if (
        ctx == CTX_REVIEW
        and review_pos is not None
        and item.media_status != MediaStatus.PENDING_REVIEW
    ):
        pending = await app.repos.media.pending_ids()
        if pending:
            await show_review(cb, app, min(review_pos, len(pending) - 1))
        else:
            await show_item(cb, app, item, CTX_VIEW)
            await show_review(None, app, 0, chat_id=cb.from_user.id)
        await safe_answer(cb, toast)
        return
    await show_item(cb, app, item, ctx)
    await safe_answer(cb, toast)


async def _prompt(cb: CallbackQuery, text: str) -> int | None:
    msg = msg_of(cb)
    chat_id = msg.chat.id if msg else cb.from_user.id
    sent = await cb.bot.send_message(chat_id, text)  # type: ignore[union-attr]
    return sent.message_id


@router.callback_query(Rev.filter())
async def on_review_nav(cb: CallbackQuery, callback_data: Rev, app: AppContext) -> None:
    toast = await show_review(cb, app, callback_data.i)
    await safe_answer(cb, toast)


@router.callback_query(Act.filter())
async def on_action(
    cb: CallbackQuery, callback_data: Act, state: FSMContext, app: AppContext
) -> None:
    a, mid = callback_data.a, callback_data.id
    ctx = callback_data.c if callback_data.c in CONTEXTS else CTX_VIEW
    item = await _load(cb, app, mid)
    if item is None:
        return
    review_pos = None
    if ctx == CTX_REVIEW:
        pending = await app.repos.media.pending_ids()
        review_pos = pending.index(mid) if mid in pending else None
    q = app.queue
    p = app.presenter
    tz = app.settings.current.tz
    chat_id = msg_of(cb).chat.id if msg_of(cb) else cb.from_user.id  # type: ignore[union-attr]
    if a in _BLOCKED_WHILE_PUBLISHING and await app.repos.publications.open_for(mid):
        await safe_answer(
            cb,
            "This video is being published to Instagram (or its result is unconfirmed). "
            "Wait for the result first.",
            alert=True,
        )
        return

    try:
        if a == "view":
            await show_item(cb, app, item, ctx)
            await safe_answer(cb)
        elif a in ("approve", "unqueue", "reject", "restore", "pub", "unpub", "skip"):
            action = {
                "approve": q.approve,
                "unqueue": q.remove,
                "reject": q.reject,
                "restore": q.restore,
                "pub": q.mark_published,
                "unpub": q.unmark_published,
                "skip": q.skip,
            }[a]
            item = await action(mid)
            toast = status_after_action(item)
            if a == "skip":
                toast = f"⏭️ Skipped — moved to #{item.queue_position}"
            elif a == "pub":
                toast = "📤 Marked as published"
            await _after_change(cb, app, item, ctx, toast, review_pos)
        elif a == "queue":
            item = await q.add(mid)
            if ctx == CTX_REVIEW:
                await _after_change(
                    cb, app, item, ctx, f"📅 Added to queue (#{item.queue_position})", review_pos
                )
            else:
                text, kb = schedule_menu(
                    item,
                    ctx,
                    tz,
                    header=f"📅 <b>Added to the posting queue (#{item.queue_position}).</b>",
                )
                await _on_card(cb, app, text, kb)
                await safe_answer(cb, "📅 Added to queue")
        elif a in ("up", "down"):
            item = await q.move(mid, -1 if a == "up" else 1)
            await show_item(cb, app, item, ctx)
            await safe_answer(cb, f"Now #{item.queue_position}")
        elif a == "discard":
            text, kb = discard_confirm(item, ctx)
            await _on_card(cb, app, text, kb)
            await safe_answer(cb)
        elif a == "discard_yes":
            item = await app.cleanup.discard(mid)
            await _after_change(cb, app, item, ctx, "🗑️ Discarded", review_pos)
        elif a == "save":
            await safe_answer(cb, "⭐ Saved — sending the video…")
            item = await app.repos.media.set_saved(mid, True)
            await show_item(cb, app, item, ctx)
            await p.send_original(chat_id, item)
        elif a == "unsave":
            item = await app.repos.media.set_saved(mid, False)
            await show_item(cb, app, item, ctx)
            await safe_answer(cb, "Removed from saved")
        elif a == "get":
            await safe_answer(cb, "📥 Sending…")
            await p.send_original(chat_id, item)
        elif a == "getcap":
            if await p.send_caption(chat_id, item):
                await safe_answer(cb, "📋 Caption sent — long-press it to copy")
            else:
                await safe_answer(cb, "This video has no caption yet.", alert=True)
        elif a == "cap":
            text, kb = caption_editor(item, ctx)
            await _on_card(cb, app, text, kb)
            await safe_answer(cb)
        elif a == "cw":
            prompt = await _prompt(
                cb,
                f"✍️ Send the new caption for video #{mid}.\n"
                f"Variables: {' '.join('{' + v + '}' for v in VARIABLES)}\n"
                "Send /cancel to keep the current caption.",
            )
            await _start_input(cb, state, Input.caption, mid, ctx, prompt)
            await safe_answer(cb)
        elif a == "cp":
            text, kb = preset_picker(item, ctx, await app.repos.presets.list())
            await _on_card(cb, app, text, kb)
            await safe_answer(cb)
        elif a == "ct":
            text, kb = hashtag_picker(item, ctx, await app.repos.hashtags.list())
            await _on_card(cb, app, text, kb)
            await safe_answer(cb)
        elif a == "co":
            item = await app.captions.use_original(mid)
            text, kb = caption_editor(item, ctx)
            await _on_card(cb, app, text, kb)
            await safe_answer(cb, "Original caption applied")
        elif a == "cc":
            item = await app.captions.clear(mid)
            text, kb = caption_editor(item, ctx)
            await _on_card(cb, app, text, kb)
            await safe_answer(cb, "Caption cleared")
        elif a == "sched":
            if item.media_status != MediaStatus.QUEUED:
                await safe_answer(cb, "Add the video to the queue first.", alert=True)
                return
            text, kb = schedule_menu(item, ctx, tz)
            await _on_card(cb, app, text, kb)
            await safe_answer(cb)
        else:
            await safe_answer(cb, "Unknown action.")
    except InvalidTransition:
        await safe_answer(
            cb, "That action isn't available for this video's current status.", alert=True
        )
        fresh = await app.repos.media.get(mid)
        if fresh:
            with contextlib.suppress(TelegramAPIError):
                await show_item(cb, app, fresh, ctx)
    except (CaptionError, ValueError, NotFound) as exc:
        await safe_answer(cb, f"⚠️ {exc}", alert=True)


_BLOCKED_WHILE_PUBLISHING = frozenset({"pub", "unpub", "discard", "discard_yes", "reject"})


@router.callback_query(XMore.filter())
async def on_more_videos(cb: CallbackQuery, callback_data: XMore, app: AppContext) -> None:
    """Collect video number ``n`` of the same X post as a separate library item."""
    item = await _load(cb, app, callback_data.id)
    if item is None:
        return
    if item.platform != "x" or not item.source_id or "/" in item.source_id:
        await safe_answer(cb, "Not available for this video.", alert=True)
        return
    if not 2 <= callback_data.n <= max(item.media_count or 0, 2):
        await safe_answer(cb, "That video number isn't in this post.", alert=True)
        return
    try:
        link = app.parser.parse(status_url(item.source_id, item.creator, callback_data.n))
    except (UnsupportedUrl, UnsafeUrl) as exc:
        await safe_answer(cb, f"⚠️ {exc}", alert=True)
        return
    in_flight = await app.downloads.find_in_flight(link)
    if in_flight is not None:
        await safe_answer(cb, f"Already being processed (job #{in_flight.id}).")
        return
    msg = msg_of(cb)
    chat_id = msg.chat.id if msg else cb.from_user.id
    job = await app.downloads.submit(link, chat_id)
    mode = app.settings.current.notify_download_started
    if mode != OFF:
        status = await app.presenter.bot.send_message(
            chat_id, job_status_text(job), disable_notification=mode != NOTIFY
        )
        await app.presenter.tag(status, "status", job_id=job.id)
        await app.repos.jobs.update(job.id, status_message_id=status.message_id)
    app.downloads.start(job.id)
    await safe_answer(cb, f"➕ Collecting video {callback_data.n}…")


async def _start_input(
    cb: CallbackQuery,
    state: FSMContext,
    st,
    media_id: int,
    ctx: str,
    prompt: int | None,  # type: ignore[no-untyped-def]
) -> None:
    msg = msg_of(cb)
    await state.set_state(st)
    await state.update_data(
        media_id=media_id,
        ctx=ctx,
        card_chat=msg.chat.id if msg else None,
        card_msg=msg.message_id if msg else None,
        card_is_media=bool(msg and is_media_message(msg)),
        prompt_msg=prompt,
    )


@router.callback_query(Apply.filter())
async def on_apply(cb: CallbackQuery, callback_data: Apply, app: AppContext) -> None:
    ctx = callback_data.c if callback_data.c in CONTEXTS else CTX_VIEW
    try:
        if callback_data.k == "p":
            item = await app.captions.apply_preset(callback_data.id, callback_data.pid)
        else:
            item = await app.captions.add_hashtags(callback_data.id, callback_data.pid)
    except (CaptionError, NotFound) as exc:
        await safe_answer(cb, f"⚠️ {exc}", alert=True)
        return
    text, kb = caption_editor(item, ctx)
    await _on_card(cb, app, text, kb)
    await safe_answer(cb, "Caption updated")


@router.callback_query(Sched.filter())
async def on_schedule(
    cb: CallbackQuery, callback_data: Sched, state: FSMContext, app: AppContext
) -> None:
    ctx = callback_data.c if callback_data.c in CONTEXTS else CTX_VIEW
    item = await _load(cb, app, callback_data.id)
    if item is None:
        return
    if item.media_status != MediaStatus.QUEUED:
        await safe_answer(cb, "This video is no longer in the queue.", alert=True)
        return
    tz = app.settings.current.tz
    now = utcnow()
    o = callback_data.o
    if o == "custom":
        prompt = await _prompt(
            cb,
            f"⏰ Send the posting time for video #{item.id} "
            f"(time zone <code>{tz.key}</code>).\n{SCHEDULE_HELP}\nSend /cancel to abort.",
        )
        await _start_input(cb, state, Input.schedule, item.id, ctx, prompt)
        await safe_answer(cb)
        return
    options = {
        "1h": lambda: now + timedelta(hours=1),
        "3h": lambda: now + timedelta(hours=3),
        "n20": lambda: next_local_time(tz, 20, now=now),
        "t9": lambda: tomorrow_at(tz, 9, now=now),
        "t12": lambda: tomorrow_at(tz, 12, now=now),
        "t18": lambda: tomorrow_at(tz, 18, now=now),
        "clear": lambda: None,
    }
    if o not in options:
        await safe_answer(cb, "Unknown option.")
        return
    when = options[o]()
    item = await app.queue.schedule(item.id, when)
    await show_item(cb, app, item, ctx)
    await safe_answer(
        cb, f"⏰ Planned for {fmt_local(when, tz)}" if when else "Planned time cleared"
    )


async def _refresh_card(app: AppContext, data: dict, item: MediaItem, note: str) -> None:
    chat_id, message_id = data.get("card_chat"), data.get("card_msg")
    ctx = data.get("ctx", CTX_VIEW)
    p = app.presenter
    text, kb = await p.render_card(item, ctx, note=note)
    if chat_id and message_id:
        try:
            if data.get("card_is_media"):
                await p.bot.edit_message_caption(
                    chat_id=chat_id, message_id=message_id, caption=text, reply_markup=kb
                )
            else:
                await p.bot.edit_message_text(
                    text, chat_id=chat_id, message_id=message_id, reply_markup=kb
                )
            return
        except TelegramBadRequest as exc:
            if "not modified" in str(exc).lower():
                return
            log.debug("Card refresh failed: %s", exc)
    owner = chat_id or next(iter(app.config.owner_ids))
    await p.send_card(owner, item, ctx, note=note)


@router.message(Input.caption, F.text)
async def on_caption_input(message: Message, state: FSMContext, app: AppContext) -> None:
    data = await state.get_data()
    try:
        item = await app.captions.set_custom(int(data["media_id"]), message.text or "")
    except CaptionError as exc:
        await message.answer(f"⚠️ {exc}. Send it again, or /cancel.")
        return
    except (NotFound, KeyError):
        await state.set_state(None)
        await message.answer("This video no longer exists.")
        return
    await state.set_state(None)
    await delete_quietly(message.bot, message.chat.id, data.get("prompt_msg"))  # type: ignore[arg-type]
    await delete_quietly(message.bot, message.chat.id, message.message_id)  # type: ignore[arg-type]
    await _refresh_card(app, data, item, "✏️ Caption updated.")


@router.message(Input.schedule, F.text)
async def on_schedule_input(message: Message, state: FSMContext, app: AppContext) -> None:
    data = await state.get_data()
    tz = app.settings.current.tz
    try:
        when = parse_when(message.text or "", tz)
        item = await app.queue.schedule(int(data["media_id"]), when)
    except ValueError as exc:
        await message.answer(f"⚠️ {exc}.\n{SCHEDULE_HELP}\nTry again, or /cancel.")
        return
    except (NotFound, KeyError):
        await state.set_state(None)
        await message.answer("This video no longer exists.")
        return
    await state.set_state(None)
    await delete_quietly(message.bot, message.chat.id, data.get("prompt_msg"))  # type: ignore[arg-type]
    await delete_quietly(message.bot, message.chat.id, message.message_id)  # type: ignore[arg-type]
    await _refresh_card(app, data, item, f"⏰ Planned for {fmt_local(when, tz)}.")


@router.message(Input.caption)
@router.message(Input.schedule)
async def on_input_not_text(message: Message) -> None:
    await message.answer("Please send text, or /cancel.")
