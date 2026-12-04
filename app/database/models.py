"""Domain models and the media lifecycle.

Acquisition and content are tracked separately:

* **Jobs** (``jobs`` table) follow a link from receipt to a stored file::

    RECEIVED → RETRIEVING → DOWNLOADING → PROCESSING → PREVIEWING → DONE
                                                    ↘ FAILED (retryable) / DUPLICATE / DISMISSED

* **Media items** (``media_items`` table) exist once a valid file is stored::

    PENDING_REVIEW → APPROVED → QUEUED → MARKED_PUBLISHED
          │              ↑ ↓        │
          ↓              └──┘       ↓
       REJECTED ───────────────→ DISCARDED (files deleted, terminal)

V2.4 adds QUEUED → PENDING_REVIEW ("Return to manual review").

``saved`` is an independent flag (a "keep" marker that protects files from retention cleanup).
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, fields
from datetime import datetime
from enum import StrEnum

from app.utils.timeutil import from_iso


class MediaStatus(StrEnum):
    PENDING_REVIEW = "PENDING_REVIEW"
    APPROVED = "APPROVED"
    QUEUED = "QUEUED"
    MARKED_PUBLISHED = "MARKED_PUBLISHED"
    REJECTED = "REJECTED"
    DISCARDED = "DISCARDED"


class JobStatus(StrEnum):
    RECEIVED = "RECEIVED"
    RETRIEVING = "RETRIEVING"
    DOWNLOADING = "DOWNLOADING"
    PROCESSING = "PROCESSING"
    PREVIEWING = "PREVIEWING"
    DONE = "DONE"
    FAILED = "FAILED"
    DUPLICATE = "DUPLICATE"
    DISMISSED = "DISMISSED"


ACTIVE_JOB_STATUSES = frozenset(
    {
        JobStatus.RECEIVED,
        JobStatus.RETRIEVING,
        JobStatus.DOWNLOADING,
        JobStatus.PROCESSING,
        JobStatus.PREVIEWING,
    }
)

MEDIA_TRANSITIONS: dict[MediaStatus, frozenset[MediaStatus]] = {
    MediaStatus.PENDING_REVIEW: frozenset(
        {MediaStatus.APPROVED, MediaStatus.QUEUED, MediaStatus.REJECTED, MediaStatus.DISCARDED}
    ),
    MediaStatus.APPROVED: frozenset(
        {MediaStatus.QUEUED, MediaStatus.MARKED_PUBLISHED, MediaStatus.DISCARDED}
    ),
    MediaStatus.QUEUED: frozenset(
        {
            MediaStatus.APPROVED,
            MediaStatus.MARKED_PUBLISHED,
            MediaStatus.DISCARDED,
            # V2.4 "Return to manual review" (e.g. for a video enrolled automatically).
            MediaStatus.PENDING_REVIEW,
        }
    ),
    MediaStatus.MARKED_PUBLISHED: frozenset({MediaStatus.APPROVED, MediaStatus.DISCARDED}),
    MediaStatus.REJECTED: frozenset({MediaStatus.PENDING_REVIEW, MediaStatus.DISCARDED}),
    MediaStatus.DISCARDED: frozenset(),
}


class InvalidTransition(Exception):
    def __init__(self, current: MediaStatus, target: MediaStatus) -> None:
        super().__init__(f"cannot move from {current} to {target}")
        self.current = current
        self.target = target


def check_transition(current: MediaStatus, target: MediaStatus) -> None:
    if target not in MEDIA_TRANSITIONS[current]:
        raise InvalidTransition(current, target)


def _from_row(cls, row: sqlite3.Row | dict):
    keys = row.keys()
    data = {f.name: row[f.name] for f in fields(cls) if f.name in keys}
    return cls(**data)


@dataclass
class MediaItem:
    id: int
    platform: str
    source_id: str | None
    original_url: str
    canonical_url: str
    creator: str | None
    original_caption: str | None
    caption: str
    duration: float | None
    width: int | None
    height: int | None
    file_size: int | None
    video_codec: str | None
    audio_codec: str | None
    container: str | None
    sha256: str | None
    original_path: str | None
    preview_path: str | None
    preview_size: int | None
    thumbnail_path: str | None
    preview_note: str | None
    tg_card_file_id: str | None
    tg_original_file_id: str | None
    status: str
    saved: int
    queue_position: int | None
    scheduled_at: str | None
    reminded_at: str | None
    published_at: str | None
    discarded_reason: str | None
    files_deleted: int
    job_id: int | None
    created_at: str
    updated_at: str
    media_count: int | None = None  # videos in the source post (X), when more than one
    community: str | None = None  # where it was posted, e.g. "r/videos" (Reddit), V2.2

    @classmethod
    def from_row(cls, row) -> MediaItem:
        return _from_row(cls, row)

    @property
    def media_status(self) -> MediaStatus:
        return MediaStatus(self.status)

    @property
    def created(self) -> datetime:
        return from_iso(self.created_at)  # type: ignore[return-value]

    @property
    def scheduled(self) -> datetime | None:
        return from_iso(self.scheduled_at)

    @property
    def is_saved(self) -> bool:
        return bool(self.saved)


@dataclass
class Job:
    id: int
    url: str
    canonical_url: str | None
    platform: str | None
    source_id: str | None
    status: str
    attempts: int
    force: int
    error_code: str | None
    error_message: str | None
    error_detail: str | None
    media_id: int | None
    duplicate_of: int | None
    chat_id: int | None
    status_message_id: int | None
    created_at: str
    updated_at: str
    finished_at: str | None
    auto_publish: str | None = None  # V2.4: JSON enrollment decided when the link was accepted

    @classmethod
    def from_row(cls, row) -> Job:
        return _from_row(cls, row)

    @property
    def job_status(self) -> JobStatus:
        return JobStatus(self.status)

    @property
    def is_active(self) -> bool:
        return self.job_status in ACTIVE_JOB_STATUSES


@dataclass
class CaptionPreset:
    id: int
    name: str
    template: str
    created_at: str
    updated_at: str

    @classmethod
    def from_row(cls, row) -> CaptionPreset:
        return _from_row(cls, row)


@dataclass
class HashtagGroup:
    id: int
    name: str
    tags: str
    created_at: str
    updated_at: str

    @classmethod
    def from_row(cls, row) -> HashtagGroup:
        return _from_row(cls, row)


class PublicationStatus(StrEnum):
    PREPARING = "PREPARING"
    UPLOADING = "UPLOADING"
    PROCESSING = "PROCESSING"
    PUBLISHING = "PUBLISHING"
    PUBLISHED = "PUBLISHED"
    FAILED = "FAILED"
    UNCERTAIN = "UNCERTAIN"  # the publish request's outcome is unknown; must be reconciled


OPEN_PUBLICATION_STATUSES = frozenset(
    {
        PublicationStatus.PREPARING,
        PublicationStatus.UPLOADING,
        PublicationStatus.PROCESSING,
        PublicationStatus.PUBLISHING,
        PublicationStatus.UNCERTAIN,
    }
)
# Statuses during which work is still running in this process (UNCERTAIN waits for the user).
RUNNING_PUBLICATION_STATUSES = OPEN_PUBLICATION_STATUSES - {PublicationStatus.UNCERTAIN}


@dataclass
class Publication:
    id: int
    media_id: int
    target: str
    account_id: str | None
    account_name: str | None
    status: str
    caption: str
    source_variant: str | None
    container_id: str | None
    container_status: str | None
    publish_requested_at: str | None
    remote_media_id: str | None
    permalink: str | None
    published_at: str | None
    error_code: str | None
    error_subcode: str | None
    error_message: str | None
    error_detail: str | None
    chat_id: int | None
    status_message_id: int | None
    created_at: str
    updated_at: str
    finished_at: str | None
    origin: str = "manual"  # V2.4: "manual" (a person tapped Publish) or "auto" (scheduler)
    schedule_id: int | None = None  # V2.4: the automatic schedule that started it
    error_kind: str | None = None  # V2.4: GraphError kind of a failure (auth, rate, network…)

    @classmethod
    def from_row(cls, row) -> Publication:
        return _from_row(cls, row)

    @property
    def pub_status(self) -> PublicationStatus:
        return PublicationStatus(self.status)

    @property
    def is_open(self) -> bool:
        return self.pub_status in OPEN_PUBLICATION_STATUSES


class ScheduleStatus(StrEnum):
    """Automatic publication schedules (V2.4)::

        SCHEDULED ──(due, claimed)──→ CLAIMED ──(publication created)──→ PUBLISHING
           ↕ PAUSED                      ↓ (nothing sent)                  ↓
           ↓ HELD (needs attention)   SCHEDULED                 PUBLISHED / FAILED / UNCERTAIN
        CANCELED (from any open state except CLAIMED/PUBLISHING)

    CLAIMED is short-lived: the scheduler owns the row while it creates the publication.
    """

    SCHEDULED = "SCHEDULED"
    PAUSED = "PAUSED"
    CLAIMED = "CLAIMED"
    PUBLISHING = "PUBLISHING"
    PUBLISHED = "PUBLISHED"
    FAILED = "FAILED"
    HELD = "HELD"
    UNCERTAIN = "UNCERTAIN"
    CANCELED = "CANCELED"


OPEN_SCHEDULE_STATUSES = frozenset(
    {
        ScheduleStatus.SCHEDULED,
        ScheduleStatus.PAUSED,
        ScheduleStatus.CLAIMED,
        ScheduleStatus.PUBLISHING,
        ScheduleStatus.HELD,
        ScheduleStatus.UNCERTAIN,
        ScheduleStatus.FAILED,
    }
)
# Open schedules nothing is running for: the owner (or a queue change) may cancel these.
CANCELABLE_SCHEDULE_STATUSES = frozenset(
    {ScheduleStatus.SCHEDULED, ScheduleStatus.PAUSED, ScheduleStatus.HELD, ScheduleStatus.FAILED}
)


@dataclass
class PublishSchedule:
    id: int
    media_id: int
    target: str
    account_id: str | None
    account_name: str | None
    origin: str  # "instant" | "delayed" | "individual"
    status: str
    scheduled_at: str
    requested_at: str | None
    caption_source: str | None
    authorized_at: str
    job_id: int | None
    publication_id: int | None
    attempts: int
    due_seen_at: str | None
    claimed_at: str | None
    notified_upcoming_at: str | None
    hold_reason: str | None
    last_error: str | None
    cancel_reason: str | None
    created_at: str
    updated_at: str
    finished_at: str | None

    @classmethod
    def from_row(cls, row) -> PublishSchedule:
        return _from_row(cls, row)

    @property
    def sched_status(self) -> ScheduleStatus:
        return ScheduleStatus(self.status)

    @property
    def is_open(self) -> bool:
        return self.sched_status in OPEN_SCHEDULE_STATUSES

    @property
    def when(self) -> datetime:
        return from_iso(self.scheduled_at)  # type: ignore[return-value]


@dataclass
class ChatMessage:
    id: int
    chat_id: int
    message_id: int
    kind: str
    media_id: int | None
    job_id: int | None
    sent_at: str
    delete_at: str | None
    deleted_at: str | None

    @classmethod
    def from_row(cls, row) -> ChatMessage:
        return _from_row(cls, row)


@dataclass
class Event:
    id: int
    created_at: str
    level: str
    kind: str
    message: str
    media_id: int | None
    job_id: int | None

    @classmethod
    def from_row(cls, row) -> Event:
        return _from_row(cls, row)
