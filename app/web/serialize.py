"""JSON shapes returned by the Mini App API.

Every field is listed explicitly: local filesystem paths, Telegram file IDs, tokens and
internal error traces are never serialised. External metadata (creator names, captions)
is returned as plain text — the frontend renders it as text, never as HTML.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from app.database.models import (
    CANCELABLE_SCHEDULE_STATUSES,
    Event,
    Job,
    MediaItem,
    MediaStatus,
    Publication,
    PublishSchedule,
    ScheduleStatus,
)
from app.downloaders import PLATFORM_NAMES, creator_handle, platform_name
from app.services.actions import available_actions
from app.services.automation import DISPLAY_LABELS, display_status, hold_text
from app.services.media import PLAYABLE_AUDIO_CODECS, PLAYABLE_CONTAINERS
from app.services.progress import ProgressTracker
from app.utils.text import clean_text
from app.web.auth import MediaSigner

STATUS_LABELS = {
    "PENDING_REVIEW": "Pending review",
    "APPROVED": "Approved",
    "QUEUED": "Queued",
    "MARKED_PUBLISHED": "Published",
    "REJECTED": "Rejected",
    "DISCARDED": "Discarded",
}
JOB_STAGE_LABELS = {
    "RECEIVED": "Queued",
    "RETRIEVING": "Retrieving",
    "DOWNLOADING": "Downloading",
    "PROCESSING": "Processing",
    "PREVIEWING": "Preparing preview",
    "DONE": "Collected",
    "FAILED": "Failed",
    "DUPLICATE": "Duplicate",
    "DISMISSED": "Dismissed",
}
BROWSER_VIDEO_CODECS = {"h264"}


def safe_link(url: str | None) -> str | None:
    """Only plain http(s) links are handed to the frontend for opening."""
    if not url:
        return None
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    return url


def browser_playable(item: MediaItem) -> bool:
    return (
        (item.container or "") in PLAYABLE_CONTAINERS
        and (item.video_codec or "") in BROWSER_VIDEO_CODECS
        and item.audio_codec in PLAYABLE_AUDIO_CODECS
    )


def media_summary(item: MediaItem, signer: MediaSigner) -> dict[str, Any]:
    has_files = not item.files_deleted and bool(item.original_path)
    has_thumb = has_files and bool(item.thumbnail_path)
    return {
        "id": item.id,
        "platform": item.platform,
        "platform_name": platform_name(item.platform),
        "creator": clean_text(item.creator, 80) or None,
        # Display form: "@name", or "u/name" on Reddit (V2.2).
        "creator_handle": creator_handle(item.platform, clean_text(item.creator, 80) or None),
        "community": clean_text(item.community, 40) or None,
        "caption": clean_text(item.caption, 280),
        "status": item.status,
        "status_label": STATUS_LABELS.get(item.status, item.status),
        "saved": item.is_saved,
        "duration": item.duration,
        "width": item.width,
        "height": item.height,
        "file_size": item.file_size,
        "created_at": item.created_at,
        "queue_position": item.queue_position,
        "scheduled_at": item.scheduled_at,
        "published_at": item.published_at,
        "files_available": has_files,
        "thumb_url": signer.url(item.id, "thumb") if has_thumb else None,
        "poster_url": signer.url(item.id, "poster") if has_files else None,
    }


def publication_dict(pub: Publication | None) -> dict[str, Any] | None:
    if pub is None:
        return None
    return {
        "id": pub.id,
        "status": pub.status,
        "account_name": pub.account_name,
        "permalink": safe_link(pub.permalink),
        "published_at": pub.published_at,
        "error_code": pub.error_code,
        "error_message": pub.error_message,
        "source_variant": pub.source_variant,
        "created_at": pub.created_at,
        "updated_at": pub.updated_at,
        "is_open": pub.is_open,
        "origin": pub.origin,
    }


def schedule_dict(
    sched: PublishSchedule | None, item: MediaItem | None, paused: bool
) -> dict[str, Any] | None:
    """An automatic publication schedule (V2.4), or None. Display status is shared with
    the classic dashboard (``app.services.automation.display_status``)."""
    if sched is None:
        return None
    key = display_status(sched, item, paused)
    st = sched.sched_status
    return {
        "id": sched.id,
        "status": sched.status,
        "display": key,
        "display_label": DISPLAY_LABELS[key],
        "origin": sched.origin,
        "scheduled_at": sched.scheduled_at,
        "requested_at": sched.requested_at,
        "account_name": sched.account_name,
        "caption_source": sched.caption_source,
        "attempts": sched.attempts,
        "hold_reason": sched.hold_reason,
        "attention": hold_text(sched) if key in ("attention", "failed") else None,
        "is_open": sched.is_open,
        "can_cancel": st in CANCELABLE_SCHEDULE_STATUSES,
        "can_reschedule": st in CANCELABLE_SCHEDULE_STATUSES,
        "can_pause": st == ScheduleStatus.SCHEDULED,
        "can_resume": st == ScheduleStatus.PAUSED,
        "irreversible": st in (ScheduleStatus.CLAIMED, ScheduleStatus.PUBLISHING),
        "publication_id": sched.publication_id,
    }


def media_detail(
    item: MediaItem,
    signer: MediaSigner,
    *,
    publishing_open: bool,
    publication: Publication | None,
    instagram_configured: bool,
    preview_available: bool,
    original_available: bool,
    schedule: PublishSchedule | None = None,
    automation_paused: bool = False,
) -> dict[str, Any]:
    data = media_summary(item, signer)
    data["caption"] = item.caption
    playable = browser_playable(item)
    playback = None
    if original_available and playable:
        playback = {
            "variant": "original",
            "url": signer.url(item.id, "original"),
            "size": item.file_size,
        }
    elif preview_available:
        playback = {
            "variant": "preview",
            "url": signer.url(item.id, "preview"),
            "size": item.preview_size,
        }
    actions = available_actions(item, publishing_open)
    can_publish = (
        instagram_configured
        and item.media_status in (MediaStatus.APPROVED, MediaStatus.QUEUED)
        and not publishing_open
        and not (publication and publication.status == "PUBLISHED")
    )
    data.update(
        {
            "original_caption": clean_text(item.original_caption, 2200) or None,
            "source_url": safe_link(item.canonical_url),
            "preview_size": item.preview_size,
            "preview_note": item.preview_note,
            "video_codec": item.video_codec,
            "audio_codec": item.audio_codec,
            "container": item.container,
            "updated_at": item.updated_at,
            "reminded_at": item.reminded_at,
            "media_count": item.media_count,
            "source_id_is_x_post": item.platform == "x"
            and bool(item.source_id)
            and "/" not in (item.source_id or ""),
            "playback": playback,
            "original_available": original_available,
            "download_url": signer.url(item.id, "original", download=True)
            if original_available
            else None,
            "actions": actions,
            "can_publish": can_publish,
            "publishing_open": publishing_open,
            "publication": publication_dict(publication),
            "auto": schedule_dict(schedule, item, automation_paused),
            "can_auto_schedule": can_publish,
        }
    )
    return data


def job_dict(job: Job, progress: ProgressTracker | None = None) -> dict[str, Any]:
    fraction = progress.get(job.id) if progress is not None and job.is_active else None
    return {
        "id": job.id,
        "platform": job.platform,
        "platform_name": platform_name(job.platform) if job.platform else "Link",
        "url": safe_link(job.url),
        "status": job.status,
        "stage": JOB_STAGE_LABELS.get(job.status, job.status),
        "active": job.is_active,
        "progress": fraction,
        "attempts": job.attempts,
        "error_code": job.error_code,
        "error_message": job.error_message,
        "has_detail": bool(job.error_detail),
        "media_id": job.media_id,
        "duplicate_of": job.duplicate_of,
        "created_at": job.created_at,
        "updated_at": job.updated_at,
        "finished_at": job.finished_at,
    }


def event_dict(ev: Event) -> dict[str, Any]:
    return {
        "id": ev.id,
        "created_at": ev.created_at,
        "level": ev.level,
        "kind": ev.kind,
        "message": ev.message,
        "media_id": ev.media_id,
        "job_id": ev.job_id,
    }


def platforms(parser: Any = None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for key, name in PLATFORM_NAMES.items():
        reason = None
        if parser is not None:
            try:
                reason = parser.adapter_for(key).unavailable_reason()
            except KeyError:
                reason = None
        out.append({"key": key, "name": name, "available": reason is None, "note": reason})
    return out
