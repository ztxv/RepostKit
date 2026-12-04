"""Media actions shared by every interface (Telegram bot and Mini App).

The lifecycle itself lives in ``MediaRepository.transition`` (validated, atomic); this module
adds the cross-cutting rules both interfaces must apply identically, such as "no status
changes while a video is being published", and tells each interface which actions make
sense for a video's current state.
"""

from __future__ import annotations

from app.database.models import MediaItem, MediaStatus
from app.database.repositories import PublicationRepository
from app.services.queue import QueueService
from app.services.storage import CleanupService

# Actions refused while a publication of the video is open (running or unconfirmed).
BLOCKED_WHILE_PUBLISHING = frozenset(
    {"mark_published", "unmark_published", "discard", "reject", "to_review"}
)

# action → statuses it can start from (mirrors MEDIA_TRANSITIONS; "save"/"unsave" are flags).
ACTION_SOURCES: dict[str, frozenset[MediaStatus]] = {
    "approve": frozenset({MediaStatus.PENDING_REVIEW}),
    "queue": frozenset({MediaStatus.PENDING_REVIEW, MediaStatus.APPROVED}),
    "unqueue": frozenset({MediaStatus.QUEUED}),
    "skip": frozenset({MediaStatus.QUEUED}),
    "to_review": frozenset({MediaStatus.QUEUED}),  # V2.4 "Return to manual review"
    "reject": frozenset({MediaStatus.PENDING_REVIEW}),
    "restore": frozenset({MediaStatus.REJECTED}),
    "mark_published": frozenset({MediaStatus.APPROVED, MediaStatus.QUEUED}),
    "unmark_published": frozenset({MediaStatus.MARKED_PUBLISHED}),
    "discard": frozenset(
        {
            MediaStatus.PENDING_REVIEW,
            MediaStatus.APPROVED,
            MediaStatus.QUEUED,
            MediaStatus.MARKED_PUBLISHED,
            MediaStatus.REJECTED,
        }
    ),
    "save": frozenset(set(MediaStatus) - {MediaStatus.DISCARDED}),
    "unsave": frozenset(set(MediaStatus) - {MediaStatus.DISCARDED}),
}
ACTIONS = frozenset(ACTION_SOURCES)
BULK_ACTIONS = frozenset({"approve", "queue", "reject", "discard"})


class ActionError(Exception):
    """A user-facing reason why an action can't be performed. Nothing was changed."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def available_actions(item: MediaItem, publishing_open: bool) -> list[str]:
    status = item.media_status
    result = []
    for action, sources in ACTION_SOURCES.items():
        if status not in sources:
            continue
        if action == "save" and item.is_saved:
            continue
        if action == "unsave" and not item.is_saved:
            continue
        if publishing_open and action in BLOCKED_WHILE_PUBLISHING:
            continue
        result.append(action)
    return result


class MediaActions:
    def __init__(
        self,
        queue: QueueService,
        cleanup: CleanupService,
        publications: PublicationRepository,
    ) -> None:
        self.queue = queue
        self.cleanup = cleanup
        self.publications = publications

    async def perform(self, media_id: int, action: str) -> MediaItem:
        """Run one action. Raises ActionError, InvalidTransition, NotFound or ValueError."""
        if action not in ACTIONS:
            raise ActionError("unknown_action", "Unknown action.")
        if action in BLOCKED_WHILE_PUBLISHING and await self.publications.open_for(media_id):
            raise ActionError(
                "publishing",
                "This video is being published to Instagram (or its result is unconfirmed). "
                "Wait for the result first.",
            )
        q = self.queue
        if action == "approve":
            return await q.approve(media_id)
        if action == "queue":
            return await q.add(media_id)
        if action == "unqueue":
            return await q.remove(media_id)
        if action == "skip":
            return await q.skip(media_id)
        if action == "reject":
            return await q.reject(media_id)
        if action == "to_review":
            return await q.to_review(media_id)
        if action == "restore":
            return await q.restore(media_id)
        if action == "mark_published":
            return await q.mark_published(media_id)
        if action == "unmark_published":
            return await q.unmark_published(media_id)
        if action == "discard":
            return await self.cleanup.discard(media_id)
        if action in ("save", "unsave"):
            return await q.media.set_saved(media_id, action == "save")
        raise ActionError("unknown_action", "Unknown action.")  # pragma: no cover
