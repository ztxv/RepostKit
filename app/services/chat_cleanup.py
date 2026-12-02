"""Optional tidying of the Telegram conversation.

This only ever deletes *Telegram messages*. It never deletes a video file, a database
record or a queue entry: everything stays available from the Media Library. (Local file
retention is a separate feature — see ``CleanupService`` in ``app.services.storage``.)

Telegram rules respected here (Bot API ``deleteMessage``):

* a bot can delete its own messages, and the user's messages in a private chat;
* only while the message is less than 48 hours old;
* RepostKit only deletes messages it recorded itself (``chat_messages``) — never unrelated
  chat history. The user's own link messages are recorded only when the owner enabled
  "Remove my link messages".

Message kinds: ``bot`` (screens, notices), ``dashboard``, ``status`` (download progress),
``pubstatus`` (publishing progress), ``temp`` (short-lived notices), ``card`` (video card),
``file`` (delivered video/caption), ``link`` (the owner's own shared link).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.database.models import ChatMessage
from app.database.repositories import (
    ChatMessageRepository,
    MediaRepository,
    PublicationRepository,
)
from app.services.settings import SettingsService
from app.utils.timeutil import from_iso, utcnow

log = logging.getLogger(__name__)

TELEGRAM_DELETE_WINDOW = timedelta(hours=48)
# Stay safely inside Telegram's window (clock skew, slow sweeps).
SAFE_DELETE_WINDOW = timedelta(hours=47, minutes=30)

# Deleter result codes
DELETED = "deleted"
GONE = "gone"  # already deleted (by the user or elsewhere)
NOT_ALLOWED = "not_allowed"  # too old / Telegram refused
FAILED = "failed"  # transient error; try again later

Deleter = Callable[[int, int], Awaitable[str]]

CLEANABLE_KINDS = ("bot", "dashboard", "status", "temp", "card", "file", "pubstatus")


@dataclass
class CleanupResult:
    deleted: int = 0
    skipped_old: int = 0
    failed: int = 0


class ChatCleanupService:
    def __init__(
        self,
        messages: ChatMessageRepository,
        media: MediaRepository,
        publications: PublicationRepository,
        settings: SettingsService,
        deleter: Deleter | None = None,
    ) -> None:
        self.messages = messages
        self.media = media
        self.publications = publications
        self.settings = settings
        self.deleter = deleter

    # ---- recording ---------------------------------------------------------------------

    async def track(
        self,
        chat_id: int,
        message_id: int,
        kind: str = "bot",
        *,
        media_id: int | None = None,
        job_id: int | None = None,
        delete_after: timedelta | None = None,
    ) -> None:
        delete_at = None
        if kind == "temp" and delete_after is None:
            minutes = self.settings.current.temp_message_minutes
            if minutes:
                delete_after = timedelta(minutes=minutes)
        if delete_after is not None:
            delete_at = utcnow() + min(delete_after, SAFE_DELETE_WINDOW)
        await self.messages.record(
            chat_id, message_id, kind, media_id=media_id, job_id=job_id, delete_at=delete_at
        )

    async def forget(self, chat_id: int, message_id: int) -> None:
        """The message was deleted by RepostKit through another path."""
        await self.messages.mark_deleted(chat_id, message_id)

    # ---- deleting ----------------------------------------------------------------------

    @staticmethod
    def _deletable(msg: ChatMessage, now: datetime) -> bool:
        sent = from_iso(msg.sent_at)
        return sent is not None and now - sent < SAFE_DELETE_WINDOW

    async def _delete(self, msg: ChatMessage, now: datetime, result: CleanupResult) -> None:
        if not self._deletable(msg, now):
            await self.messages.mark_deleted(msg.chat_id, msg.message_id)
            result.skipped_old += 1
            return
        if self.deleter is None:
            result.failed += 1
            return
        outcome = await self.deleter(msg.chat_id, msg.message_id)
        if outcome in (DELETED, GONE):
            await self.messages.mark_deleted(msg.chat_id, msg.message_id)
            result.deleted += outcome == DELETED
        elif outcome == NOT_ALLOWED:
            await self.messages.mark_deleted(msg.chat_id, msg.message_id)
            result.skipped_old += 1
        else:
            result.failed += 1

    async def _protected_media(self) -> set[int]:
        """Videos whose card must stay: pending review, or a publication still open."""
        pending = set(await self.media.pending_ids())
        return pending | await self.publications.media_ids_with_open()

    async def sweep(self, now: datetime | None = None) -> CleanupResult:
        """Delete messages whose automatic deletion time has come (called every minute)."""
        now = now or utcnow()
        result = CleanupResult()
        for msg in await self.messages.due(now):
            await self._delete(msg, now, result)
        hours = self.settings.current.card_cleanup_hours
        if hours:
            protected = await self._protected_media()
            cards = await self.messages.live(
                ["card"],
                sent_before=now - timedelta(hours=hours),
                sent_after=now - SAFE_DELETE_WINDOW,
            )
            for msg in cards:
                if msg.media_id is None or msg.media_id in protected:
                    continue
                await self._delete(msg, now, result)
        await self.messages.prune(now - TELEGRAM_DELETE_WINDOW - timedelta(hours=24))
        return result

    async def eligible(
        self, chat_id: int, keep: Iterable[int] = (), now: datetime | None = None
    ) -> list[ChatMessage]:
        """Messages "Clean up chat now" would delete in ``chat_id``."""
        now = now or utcnow()
        keep = set(keep)
        kinds = list(CLEANABLE_KINDS)
        if self.settings.current.delete_link_messages:
            kinds.append("link")
        protected = await self._protected_media()
        result = []
        for msg in await self.messages.live(
            kinds, sent_after=now - SAFE_DELETE_WINDOW, chat_id=chat_id
        ):
            if msg.message_id in keep:
                continue
            if msg.kind in ("card", "pubstatus") and msg.media_id in protected:
                continue
            result.append(msg)
        return result

    async def cleanup_now(
        self, chat_id: int, keep: Iterable[int] = (), now: datetime | None = None
    ) -> CleanupResult:
        now = now or utcnow()
        result = CleanupResult()
        for msg in await self.eligible(chat_id, keep, now):
            await self._delete(msg, now, result)
            await asyncio.sleep(0)  # stay responsive on large batches
        return result

    async def delete_link_message(self, chat_id: int | None, job_id: int) -> None:
        """Remove the owner's link message for a collected job, if they opted in."""
        if not chat_id or not self.settings.current.delete_link_messages:
            return
        for msg in await self.messages.live(["link"], chat_id=chat_id, limit=200):
            if msg.job_id == job_id:
                await self._delete(msg, utcnow(), CleanupResult())

    async def previous_dashboards(self, chat_id: int, keep: int | None = None) -> None:
        if not self.settings.current.replace_dashboard:
            return
        now = utcnow()
        for msg in await self.messages.live(
            ["dashboard"], chat_id=chat_id, sent_after=now - SAFE_DELETE_WINDOW
        ):
            if msg.message_id != keep:
                await self._delete(msg, now, CleanupResult())

    async def summary(self) -> dict[str, int]:
        return await self.messages.counts()
