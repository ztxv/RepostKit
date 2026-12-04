"""Posting queue operations and the restart-safe reminder loop.

Reminders never publish anything: the queue organises videos and reminds the owner when a
planned time arrives. (V2.4 automatic publication schedules are separate — see
``app.services.automation`` — and a reminder never turns into one.) Reminders are claimed
atomically in SQLite (``reminded_at``), so a reminder is delivered at most once even
across restarts or overlapping ticks.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime

from app.database.models import MediaItem, MediaStatus
from app.database.repositories import EventRepository, MediaRepository, ScheduleRepository
from app.services.settings import SettingsService
from app.utils.timeutil import fmt_local, utcnow

log = logging.getLogger(__name__)

ReminderSender = Callable[[MediaItem], Awaitable[None]]


class DeliveryError(Exception):
    """Raised by a reminder sender. ``transient`` failures release the claim for a retry."""

    def __init__(self, message: str, transient: bool) -> None:
        super().__init__(message)
        self.transient = transient


class QueueService:
    def __init__(
        self,
        media: MediaRepository,
        events: EventRepository,
        settings: SettingsService,
        schedules: ScheduleRepository | None = None,
    ) -> None:
        self.media = media
        self.events = events
        self.settings = settings
        self.schedules = schedules

    async def approve(self, media_id: int) -> MediaItem:
        item = await self.media.transition(media_id, MediaStatus.APPROVED)
        await self.events.log("approved", f"Approved video #{media_id}", media_id=media_id)
        return item

    async def add(self, media_id: int) -> MediaItem:
        """Approve (implicitly) and append to the queue."""
        item = await self.media.transition(media_id, MediaStatus.QUEUED)
        await self.events.log(
            "queued",
            f"Queued video #{media_id} at position {item.queue_position}",
            media_id=media_id,
        )
        return item

    async def remove(self, media_id: int) -> MediaItem:
        """Back to the library as an approved video."""
        item = await self.media.transition(media_id, MediaStatus.APPROVED)
        await self.events.log(
            "unqueued", f"Removed video #{media_id} from the queue", media_id=media_id
        )
        return item

    async def reject(self, media_id: int) -> MediaItem:
        item = await self.media.transition(media_id, MediaStatus.REJECTED)
        await self.events.log("rejected", f"Rejected video #{media_id}", media_id=media_id)
        return item

    async def restore(self, media_id: int) -> MediaItem:
        item = await self.media.transition(media_id, MediaStatus.PENDING_REVIEW)
        await self.events.log(
            "restored", f"Restored video #{media_id} to review", media_id=media_id
        )
        return item

    async def to_review(self, media_id: int) -> MediaItem:
        """V2.4 "Return to manual review": out of the queue and back to Pending review.
        Any not-yet-started automatic schedule is canceled; caption and favourites stay."""
        item = await self.media.transition(media_id, MediaStatus.PENDING_REVIEW)
        await self.events.log(
            "to_review", f"Returned video #{media_id} to manual review", media_id=media_id
        )
        return item

    async def mark_published(self, media_id: int) -> MediaItem:
        item = await self.media.transition(media_id, MediaStatus.MARKED_PUBLISHED)
        await self.events.log(
            "published", f"Video #{media_id} manually marked as published", media_id=media_id
        )
        return item

    async def unmark_published(self, media_id: int) -> MediaItem:
        item = await self.media.transition(media_id, MediaStatus.APPROVED)
        await self.events.log(
            "unpublished", f"Undid 'published' for video #{media_id}", media_id=media_id
        )
        return item

    async def schedule(self, media_id: int, when: datetime | None) -> MediaItem:
        item = await self.media.set_schedule(media_id, when)
        if when is not None:
            label = fmt_local(when, self.settings.current.tz)
            await self.events.log(
                "scheduled", f"Video #{media_id} planned for {label}", media_id=media_id
            )
        return item

    async def skip(self, media_id: int) -> MediaItem:
        """Skip this slot: clear the planned time and move to the end of the queue.

        V2.4: a pending automatic publication of the video is canceled too (safer than
        publishing a video the owner chose to skip)."""
        await self.media.set_schedule(media_id, None)
        if self.schedules is not None:
            await self.schedules.cancel_for_media(media_id, "skipped")
        item = await self.media.move_to_end(media_id)
        await self.events.log(
            "skipped", f"Skipped video #{media_id} (moved to end of queue)", media_id=media_id
        )
        return item

    async def move(self, media_id: int, delta: int) -> MediaItem:
        return await self.media.move_in_queue(media_id, delta)


class ReminderService:
    def __init__(
        self,
        media: MediaRepository,
        events: EventRepository,
        settings: SettingsService,
        sender: ReminderSender,
        interval: float = 30,
    ) -> None:
        self.media = media
        self.events = events
        self.settings = settings
        self.sender = sender
        self.interval = interval

    async def tick(self, now: datetime | None = None) -> int:
        """Deliver all due reminders once. Returns the number delivered."""
        if not self.settings.current.reminders_enabled:
            return 0
        now = now or utcnow()
        delivered = 0
        for item in await self.media.due_reminders(now):
            if not await self.media.claim_reminder(item.id, now):
                continue  # someone else claimed it, or it changed meanwhile
            try:
                await self.sender(item)
            except DeliveryError as exc:
                if exc.transient:
                    await self.media.release_reminder(item.id)
                    log.warning("Reminder for #%s failed transiently; will retry: %s", item.id, exc)
                else:
                    log.error("Reminder for #%s could not be delivered: %s", item.id, exc)
                continue
            except Exception:
                log.exception("Reminder for #%s failed", item.id)
                continue
            delivered += 1
            await self.events.log(
                "reminder", f"Sent posting reminder for video #{item.id}", media_id=item.id
            )
        return delivered

    async def run_forever(self) -> None:
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Reminder loop error")
            await asyncio.sleep(self.interval)
