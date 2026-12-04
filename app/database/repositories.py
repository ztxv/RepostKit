"""Repositories: the only place that writes SQL. State changes are validated and atomic."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from app.database.db import Database, Tx
from app.database.models import (
    ACTIVE_JOB_STATUSES,
    CANCELABLE_SCHEDULE_STATUSES,
    OPEN_PUBLICATION_STATUSES,
    OPEN_SCHEDULE_STATUSES,
    RUNNING_PUBLICATION_STATUSES,
    CaptionPreset,
    ChatMessage,
    Event,
    HashtagGroup,
    Job,
    JobStatus,
    MediaItem,
    MediaStatus,
    Publication,
    PublicationStatus,
    PublishSchedule,
    ScheduleStatus,
    check_transition,
)
from app.utils.timeutil import now_iso, to_iso

ACTIVE_LIBRARY_STATUSES = (
    MediaStatus.PENDING_REVIEW,
    MediaStatus.APPROVED,
    MediaStatus.QUEUED,
    MediaStatus.MARKED_PUBLISHED,
)

_MEDIA_COLUMNS = {
    "platform",
    "source_id",
    "original_url",
    "canonical_url",
    "creator",
    "original_caption",
    "caption",
    "duration",
    "width",
    "height",
    "file_size",
    "video_codec",
    "audio_codec",
    "container",
    "sha256",
    "original_path",
    "preview_path",
    "preview_size",
    "thumbnail_path",
    "preview_note",
    "status",
    "saved",
    "job_id",
    "media_count",
    "community",
}


class NotFound(Exception):
    pass


_OPEN_SCHED = tuple(sorted(s.value for s in OPEN_SCHEDULE_STATUSES))
_CANCELABLE_SCHED = tuple(sorted(s.value for s in CANCELABLE_SCHEDULE_STATUSES))
_OPEN_PUB_ALL = tuple(sorted(s.value for s in OPEN_PUBLICATION_STATUSES))
_RUNNING_PUB = tuple(sorted(s.value for s in RUNNING_PUBLICATION_STATUSES))
# SQL condition: the media row (``id``) has no open schedule and no open publication.
_NOT_PROTECTED = (
    "id NOT IN (SELECT media_id FROM publish_schedules WHERE status IN ("
    + ",".join("?" for _ in _OPEN_SCHED)
    + ")) AND id NOT IN (SELECT media_id FROM publications WHERE status IN ("
    + ",".join("?" for _ in _OPEN_PUB_ALL)
    + "))"
)


def _placeholders(values: Iterable[Any]) -> str:
    return ",".join("?" for _ in values)


class MediaRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    # ---- reads -------------------------------------------------------------------------

    async def get(self, media_id: int) -> MediaItem | None:
        row = await self.db.fetchone("SELECT * FROM media_items WHERE id = ?", (media_id,))
        return MediaItem.from_row(row) if row else None

    async def require(self, media_id: int) -> MediaItem:
        item = await self.get(media_id)
        if item is None:
            raise NotFound(f"media item {media_id} not found")
        return item

    async def find_duplicate(
        self, platform: str, source_id: str | None, canonical_url: str | None
    ) -> MediaItem | None:
        """Newest non-discarded item with the same platform media ID or canonical URL."""
        row = await self.db.fetchone(
            """
            SELECT * FROM media_items
            WHERE status != 'DISCARDED'
              AND ((? IS NOT NULL AND platform = ? AND source_id = ?) OR canonical_url = ?)
            ORDER BY id DESC LIMIT 1
            """,
            (source_id, platform, source_id, canonical_url or ""),
        )
        return MediaItem.from_row(row) if row else None

    async def find_by_sha256(self, sha256: str) -> MediaItem | None:
        row = await self.db.fetchone(
            "SELECT * FROM media_items WHERE sha256 = ? AND status != 'DISCARDED' "
            "ORDER BY id DESC LIMIT 1",
            (sha256,),
        )
        return MediaItem.from_row(row) if row else None

    @staticmethod
    def _filters(
        statuses: Iterable[str] | None,
        platform: str | None,
        saved: bool | None,
        search: str | None = None,
    ) -> tuple[str, list[Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if search:
            # Plain substring match (LIKE with escaped wildcards) on creator, captions and
            # community (e.g. "r/videos").
            term = "%" + search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            clause = (
                "(creator LIKE ? ESCAPE '\\' OR caption LIKE ? ESCAPE '\\' "
                "OR original_caption LIKE ? ESCAPE '\\' OR community LIKE ? ESCAPE '\\'"
            )
            params.extend([term, term, term, term])
            digits = search.lstrip("#")
            if digits.isdigit() and len(digits) <= 12:
                clause += " OR id = ?"
                params.append(int(digits))
            clauses.append(clause + ")")
        if statuses is not None:
            statuses = list(statuses)
            clauses.append(f"status IN ({_placeholders(statuses)})")
            params.extend(statuses)
        if platform:
            clauses.append("platform = ?")
            params.append(platform)
        if saved is not None:
            clauses.append("saved = ?")
            params.append(1 if saved else 0)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        return where, params

    async def list(
        self,
        statuses: Iterable[str] | None = None,
        platform: str | None = None,
        saved: bool | None = None,
        newest_first: bool = True,
        limit: int = 10,
        offset: int = 0,
        search: str | None = None,
    ) -> list[MediaItem]:
        where, params = self._filters(statuses, platform, saved, search)
        order = "DESC" if newest_first else "ASC"
        rows = await self.db.fetchall(
            f"SELECT * FROM media_items {where} ORDER BY created_at {order}, id {order} "
            "LIMIT ? OFFSET ?",
            (*params, limit, offset),
        )
        return [MediaItem.from_row(r) for r in rows]

    async def count(
        self,
        statuses: Iterable[str] | None = None,
        platform: str | None = None,
        saved: bool | None = None,
        search: str | None = None,
    ) -> int:
        where, params = self._filters(statuses, platform, saved, search)
        return int(await self.db.scalar(f"SELECT COUNT(*) FROM media_items {where}", params) or 0)

    async def counts_by_status(self) -> dict[str, int]:
        rows = await self.db.fetchall("SELECT status, COUNT(*) FROM media_items GROUP BY status")
        counts = {s.value: 0 for s in MediaStatus}
        counts.update({r[0]: int(r[1]) for r in rows})
        return counts

    async def count_saved(self) -> int:
        return int(
            await self.db.scalar(
                "SELECT COUNT(*) FROM media_items WHERE saved = 1 AND status != 'DISCARDED'"
            )
            or 0
        )

    async def pending_ids(self) -> list[int]:
        rows = await self.db.fetchall(
            "SELECT id FROM media_items WHERE status = 'PENDING_REVIEW' ORDER BY created_at, id"
        )
        return [int(r[0]) for r in rows]

    async def last_success_by_platform(self) -> dict[str, str]:
        rows = await self.db.fetchall(
            "SELECT platform, MAX(created_at) FROM media_items GROUP BY platform"
        )
        return {r[0]: r[1] for r in rows}

    # ---- creation & simple updates -----------------------------------------------------

    async def create(self, **values: Any) -> MediaItem:
        unknown = set(values) - _MEDIA_COLUMNS
        if unknown:
            raise ValueError(f"unknown media columns: {sorted(unknown)}")
        values.setdefault("status", MediaStatus.PENDING_REVIEW.value)
        if values["status"] == MediaStatus.QUEUED:
            raise ValueError("new items cannot start in the queue")
        now = now_iso()
        values["created_at"] = now
        values["updated_at"] = now
        cols = ",".join(values)
        cur = await self.db.execute(
            f"INSERT INTO media_items ({cols}) VALUES ({_placeholders(values)})",
            tuple(values.values()),
        )
        return await self.require(int(cur.lastrowid))  # type: ignore[arg-type]

    async def _update(self, media_id: int, **values: Any) -> MediaItem:
        values["updated_at"] = now_iso()
        sets = ",".join(f"{k} = ?" for k in values)
        await self.db.execute(
            f"UPDATE media_items SET {sets} WHERE id = ?",
            (*values.values(), media_id),
        )
        return await self.require(media_id)

    async def set_caption(self, media_id: int, caption: str) -> MediaItem:
        await self.require(media_id)
        return await self._update(media_id, caption=caption)

    async def set_saved(self, media_id: int, saved: bool) -> MediaItem:
        item = await self.require(media_id)
        if item.media_status == MediaStatus.DISCARDED and saved:
            raise ValueError("discarded videos cannot be saved")
        return await self._update(media_id, saved=1 if saved else 0)

    async def set_card_file_id(self, media_id: int, file_id: str | None) -> None:
        await self._update(media_id, tg_card_file_id=file_id)

    async def set_original_file_id(self, media_id: int, file_id: str | None) -> None:
        await self._update(media_id, tg_original_file_id=file_id)

    async def mark_files_deleted(self, media_id: int) -> None:
        await self._update(
            media_id,
            files_deleted=1,
            original_path=None,
            preview_path=None,
            thumbnail_path=None,
        )

    # ---- lifecycle ---------------------------------------------------------------------

    async def _load(self, tx: Tx, media_id: int) -> MediaItem:
        row = await tx.fetchone("SELECT * FROM media_items WHERE id = ?", (media_id,))
        if row is None:
            raise NotFound(f"media item {media_id} not found")
        return MediaItem.from_row(row)

    @staticmethod
    async def _leave_queue(tx: Tx, item: MediaItem) -> None:
        if item.queue_position is None:
            return
        await tx.execute(
            "UPDATE media_items SET queue_position = queue_position - 1 "
            "WHERE status = 'QUEUED' AND queue_position > ?",
            (item.queue_position,),
        )

    async def transition(
        self, media_id: int, target: MediaStatus, *, reason: str | None = None
    ) -> MediaItem:
        """Move an item to ``target`` (validated); keeps queue positions consistent."""
        async with self.db.transaction() as tx:
            item = await self._load(tx, media_id)
            current = item.media_status
            if current == target:
                return item
            check_transition(current, target)
            now = now_iso()
            values: dict[str, Any] = {"status": target.value, "updated_at": now}
            if current == MediaStatus.QUEUED:
                await self._leave_queue(tx, item)
                values.update(queue_position=None, scheduled_at=None, reminded_at=None)
                # V2.4: an automatic schedule only lives in the queue. Leaving the queue
                # cancels it (the video and its caption are kept); one that is already
                # publishing is left to finish.
                await tx.execute(
                    "UPDATE publish_schedules SET status = 'CANCELED', cancel_reason = ?, "
                    "updated_at = ?, finished_at = ? WHERE media_id = ? "
                    f"AND status IN ({_placeholders(_CANCELABLE_SCHED)})",
                    (f"left_queue:{target.value}", now, now, media_id, *_CANCELABLE_SCHED),
                )
            if target == MediaStatus.QUEUED:
                row = await tx.fetchone(
                    "SELECT COALESCE(MAX(queue_position), 0) FROM media_items "
                    "WHERE status = 'QUEUED'"
                )
                values["queue_position"] = int(row[0]) + 1 if row else 1
            if target == MediaStatus.MARKED_PUBLISHED:
                values["published_at"] = now
            elif current == MediaStatus.MARKED_PUBLISHED:
                values["published_at"] = None
            if target == MediaStatus.DISCARDED:
                values["discarded_reason"] = reason or "user"
                values["saved"] = 0
            sets = ",".join(f"{k} = ?" for k in values)
            await tx.execute(
                f"UPDATE media_items SET {sets} WHERE id = ?",
                (*values.values(), media_id),
            )
            return await self._load(tx, media_id)

    async def expire_for_retention(self, media_id: int, eligible: Iterable[str]) -> bool:
        """Atomically discard an item only if it is still eligible (status unchanged, not saved)."""
        eligible = list(eligible)
        cur = await self.db.execute(
            f"UPDATE media_items SET status = 'DISCARDED', discarded_reason = 'retention', "
            f"updated_at = ? WHERE id = ? AND saved = 0 AND status IN ({_placeholders(eligible)}) "
            f"AND {_NOT_PROTECTED}",
            (now_iso(), media_id, *eligible, *_OPEN_SCHED, *_OPEN_PUB_ALL),
        )
        return cur.rowcount == 1

    # ---- queue -------------------------------------------------------------------------

    async def queue(self, limit: int = 100, offset: int = 0) -> list[MediaItem]:
        rows = await self.db.fetchall(
            "SELECT * FROM media_items WHERE status = 'QUEUED' ORDER BY queue_position "
            "LIMIT ? OFFSET ?",
            (limit, offset),
        )
        return [MediaItem.from_row(r) for r in rows]

    async def move_in_queue(self, media_id: int, delta: int) -> MediaItem:
        """Move up (delta<0) or down (delta>0) by swapping with neighbours. Clamped to bounds."""
        async with self.db.transaction() as tx:
            item = await self._load(tx, media_id)
            if item.queue_position is None:
                raise ValueError("video is not in the queue")
            row = await tx.fetchone("SELECT COUNT(*) FROM media_items WHERE status = 'QUEUED'")
            total = int(row[0]) if row else 0
            new_pos = max(1, min(total, item.queue_position + delta))
            if new_pos == item.queue_position:
                return item
            if new_pos < item.queue_position:
                await tx.execute(
                    "UPDATE media_items SET queue_position = queue_position + 1 "
                    "WHERE status = 'QUEUED' AND queue_position >= ? AND queue_position < ?",
                    (new_pos, item.queue_position),
                )
            else:
                await tx.execute(
                    "UPDATE media_items SET queue_position = queue_position - 1 "
                    "WHERE status = 'QUEUED' AND queue_position > ? AND queue_position <= ?",
                    (item.queue_position, new_pos),
                )
            await tx.execute(
                "UPDATE media_items SET queue_position = ?, updated_at = ? WHERE id = ?",
                (new_pos, now_iso(), media_id),
            )
            return await self._load(tx, media_id)

    async def move_to_end(self, media_id: int) -> MediaItem:
        return await self.move_in_queue(media_id, 1_000_000)

    async def set_schedule(self, media_id: int, when: datetime | None) -> MediaItem:
        async with self.db.transaction() as tx:
            item = await self._load(tx, media_id)
            if item.media_status != MediaStatus.QUEUED:
                raise ValueError("only queued videos can be scheduled")
            await tx.execute(
                "UPDATE media_items SET scheduled_at = ?, reminded_at = NULL, updated_at = ? "
                "WHERE id = ?",
                (to_iso(when) if when else None, now_iso(), media_id),
            )
            return await self._load(tx, media_id)

    async def due_reminders(self, now: datetime) -> list[MediaItem]:
        rows = await self.db.fetchall(
            "SELECT * FROM media_items WHERE status = 'QUEUED' AND scheduled_at IS NOT NULL "
            "AND reminded_at IS NULL AND scheduled_at <= ? ORDER BY scheduled_at",
            (to_iso(now),),
        )
        return [MediaItem.from_row(r) for r in rows]

    async def claim_reminder(self, media_id: int, now: datetime) -> bool:
        """Atomically mark a reminder as sent. Only one caller can ever win the claim."""
        cur = await self.db.execute(
            "UPDATE media_items SET reminded_at = ? WHERE id = ? AND status = 'QUEUED' "
            "AND reminded_at IS NULL AND scheduled_at IS NOT NULL AND scheduled_at <= ?",
            (to_iso(now), media_id, to_iso(now)),
        )
        return cur.rowcount == 1

    async def release_reminder(self, media_id: int) -> None:
        await self.db.execute("UPDATE media_items SET reminded_at = NULL WHERE id = ?", (media_id,))

    # ---- retention ---------------------------------------------------------------------

    async def retention_candidates(
        self, older_than: datetime, statuses: Iterable[str]
    ) -> list[MediaItem]:
        statuses = list(statuses)
        # V2.4: videos with an open automatic schedule or publication are never eligible.
        rows = await self.db.fetchall(
            f"SELECT * FROM media_items WHERE saved = 0 AND files_deleted = 0 "
            f"AND status IN ({_placeholders(statuses)}) AND created_at < ? "
            f"AND {_NOT_PROTECTED} ORDER BY created_at",
            (*statuses, to_iso(older_than), *_OPEN_SCHED, *_OPEN_PUB_ALL),
        )
        return [MediaItem.from_row(r) for r in rows]

    async def discarded_with_files(self) -> list[MediaItem]:
        """Discarded items whose file deletion never completed (e.g. interrupted by a crash)."""
        rows = await self.db.fetchall(
            "SELECT * FROM media_items WHERE status = 'DISCARDED' AND files_deleted = 0"
        )
        return [MediaItem.from_row(r) for r in rows]

    async def referenced_paths(self) -> set[str]:
        rows = await self.db.fetchall(
            "SELECT original_path, preview_path, thumbnail_path FROM media_items"
        )
        return {p for r in rows for p in r if p}


class JobRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def create(
        self,
        url: str,
        *,
        platform: str | None,
        canonical_url: str | None,
        source_id: str | None,
        chat_id: int | None,
        force: bool = False,
        auto_publish: dict[str, Any] | None = None,
    ) -> Job:
        """``auto_publish`` (V2.4) persists the automation decision made when the link was
        accepted; ``None`` means the video is collected for manual review only."""
        now = now_iso()
        cur = await self.db.execute(
            "INSERT INTO jobs (url, canonical_url, platform, source_id, status, force, chat_id, "
            "created_at, updated_at, auto_publish) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                url,
                canonical_url,
                platform,
                source_id,
                JobStatus.RECEIVED.value,
                int(force),
                chat_id,
                now,
                now,
                json.dumps(auto_publish) if auto_publish else None,
            ),
        )
        return await self.require(int(cur.lastrowid))  # type: ignore[arg-type]

    async def get(self, job_id: int) -> Job | None:
        row = await self.db.fetchone("SELECT * FROM jobs WHERE id = ?", (job_id,))
        return Job.from_row(row) if row else None

    async def require(self, job_id: int) -> Job:
        job = await self.get(job_id)
        if job is None:
            raise NotFound(f"job {job_id} not found")
        return job

    async def update(self, job_id: int, **values: Any) -> Job:
        if "status" in values:
            values["status"] = JobStatus(values["status"]).value
            if values["status"] not in ACTIVE_JOB_STATUSES:
                values.setdefault("finished_at", now_iso())
        values["updated_at"] = now_iso()
        sets = ",".join(f"{k} = ?" for k in values)
        await self.db.execute(
            f"UPDATE jobs SET {sets} WHERE id = ?",
            (*values.values(), job_id),
        )
        return await self.require(job_id)

    async def increment_attempts(self, job_id: int) -> int:
        await self.db.execute(
            "UPDATE jobs SET attempts = attempts + 1, updated_at = ? WHERE id = ?",
            (now_iso(), job_id),
        )
        return int(await self.db.scalar("SELECT attempts FROM jobs WHERE id = ?", (job_id,)))

    async def reset_for_retry(self, job_id: int, *, force: bool | None = None) -> bool:
        """FAILED/DUPLICATE → RECEIVED. Returns False if the job is not in a retryable state."""
        extra = ", force = ?" if force is not None else ""
        params: list[Any] = [JobStatus.RECEIVED.value, now_iso()]
        if force is not None:
            params.append(int(force))
        params.append(job_id)
        sql = (
            "UPDATE jobs SET status = ?, error_code = NULL, error_message = NULL, "
            "error_detail = NULL, duplicate_of = NULL, finished_at = NULL, updated_at = ?"
            + extra
            + " WHERE id = ? AND status IN ('FAILED', 'DUPLICATE')"
        )
        cur = await self.db.execute(
            sql,
            params,
        )
        return cur.rowcount == 1

    async def list_by_status(
        self,
        statuses: Iterable[str],
        limit: int = 10,
        offset: int = 0,
        *,
        updated_after: str | None = None,
    ) -> list[Job]:
        statuses = list(statuses)
        rows = await self.db.fetchall(
            f"SELECT * FROM jobs WHERE status IN ({_placeholders(statuses)}) "
            "AND (? IS NULL OR updated_at > ?) ORDER BY id DESC LIMIT ? OFFSET ?",
            (*statuses, updated_after, updated_after, limit, offset),
        )
        return [Job.from_row(r) for r in rows]

    async def dismiss_finished(self) -> int:
        """Acknowledge every failed or duplicate job at once (V2.3). Active jobs, completed
        jobs and their media are untouched. Returns how many were dismissed."""
        cur = await self.db.execute(
            "UPDATE jobs SET status = ?, updated_at = ? WHERE status IN (?, ?)",
            (
                JobStatus.DISMISSED.value,
                now_iso(),
                JobStatus.FAILED.value,
                JobStatus.DUPLICATE.value,
            ),
        )
        return int(cur.rowcount or 0)

    async def count_by_status(self, statuses: Iterable[str]) -> int:
        statuses = list(statuses)
        return int(
            await self.db.scalar(
                f"SELECT COUNT(*) FROM jobs WHERE status IN ({_placeholders(statuses)})",
                statuses,
            )
            or 0
        )

    async def active(self) -> list[Job]:
        return await self.list_by_status([s.value for s in ACTIVE_JOB_STATUSES], limit=1000)

    async def find_active_duplicate(
        self, job_id: int, platform: str | None, source_id: str | None, canonical_url: str | None
    ) -> Job | None:
        statuses = [s.value for s in ACTIVE_JOB_STATUSES]
        row = await self.db.fetchone(
            f"SELECT * FROM jobs WHERE id != ? AND status IN ({_placeholders(statuses)}) "
            "AND ((? IS NOT NULL AND platform = ? AND source_id = ?) OR canonical_url = ?) "
            "ORDER BY id LIMIT 1",
            (job_id, *statuses, source_id, platform, source_id, canonical_url or ""),
        )
        return Job.from_row(row) if row else None

    async def recent_failures(self, limit: int = 5) -> list[Job]:
        return await self.list_by_status([JobStatus.FAILED.value], limit=limit)

    async def last_outcome_by_platform(self) -> dict[str, tuple[str, str]]:
        """platform → (status, finished_at) of the most recently finished DONE/FAILED job."""
        rows = await self.db.fetchall(
            """
            SELECT platform, status, finished_at FROM jobs j
            WHERE status IN ('DONE', 'FAILED') AND platform IS NOT NULL AND finished_at IS NOT NULL
              AND finished_at = (SELECT MAX(finished_at) FROM jobs j2
                                 WHERE j2.platform = j.platform AND j2.status IN ('DONE','FAILED'))
            """
        )
        return {r[0]: (r[1], r[2]) for r in rows}

    async def failures_since(self, platform: str, since_iso: str) -> int:
        return int(
            await self.db.scalar(
                "SELECT COUNT(*) FROM jobs WHERE platform = ? AND status = 'FAILED' "
                "AND finished_at >= ?",
                (platform, since_iso),
            )
            or 0
        )


class PresetRepository:
    """Caption presets."""

    def __init__(self, db: Database) -> None:
        self.db = db

    async def list(self) -> list[CaptionPreset]:
        rows = await self.db.fetchall(
            "SELECT * FROM caption_presets ORDER BY name COLLATE NOCASE, id"
        )
        return [CaptionPreset.from_row(r) for r in rows]

    async def get(self, preset_id: int) -> CaptionPreset | None:
        row = await self.db.fetchone("SELECT * FROM caption_presets WHERE id = ?", (preset_id,))
        return CaptionPreset.from_row(row) if row else None

    async def create(self, name: str, template: str) -> CaptionPreset:
        now = now_iso()
        cur = await self.db.execute(
            "INSERT INTO caption_presets (name, template, created_at, updated_at) VALUES (?,?,?,?)",
            (name, template, now, now),
        )
        return await self.get(int(cur.lastrowid))  # type: ignore[arg-type,return-value]

    async def update(
        self, preset_id: int, *, name: str | None = None, template: str | None = None
    ) -> CaptionPreset:
        current = await self.get(preset_id)
        if current is None:
            raise NotFound("preset not found")
        await self.db.execute(
            "UPDATE caption_presets SET name = ?, template = ?, updated_at = ? WHERE id = ?",
            (
                name or current.name,
                template if template is not None else current.template,
                now_iso(),
                preset_id,
            ),
        )
        return await self.get(preset_id)  # type: ignore[return-value]

    async def delete(self, preset_id: int) -> bool:
        cur = await self.db.execute("DELETE FROM caption_presets WHERE id = ?", (preset_id,))
        return cur.rowcount == 1


class HashtagRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def list(self) -> list[HashtagGroup]:
        rows = await self.db.fetchall(
            "SELECT * FROM hashtag_groups ORDER BY name COLLATE NOCASE, id"
        )
        return [HashtagGroup.from_row(r) for r in rows]

    async def get(self, group_id: int) -> HashtagGroup | None:
        row = await self.db.fetchone("SELECT * FROM hashtag_groups WHERE id = ?", (group_id,))
        return HashtagGroup.from_row(row) if row else None

    async def create(self, name: str, tags: str) -> HashtagGroup:
        now = now_iso()
        cur = await self.db.execute(
            "INSERT INTO hashtag_groups (name, tags, created_at, updated_at) VALUES (?,?,?,?)",
            (name, tags, now, now),
        )
        return await self.get(int(cur.lastrowid))  # type: ignore[arg-type,return-value]

    async def update(
        self, group_id: int, *, name: str | None = None, tags: str | None = None
    ) -> HashtagGroup:
        current = await self.get(group_id)
        if current is None:
            raise NotFound("hashtag group not found")
        await self.db.execute(
            "UPDATE hashtag_groups SET name = ?, tags = ?, updated_at = ? WHERE id = ?",
            (name or current.name, tags if tags is not None else current.tags, now_iso(), group_id),
        )
        return await self.get(group_id)  # type: ignore[return-value]

    async def delete(self, group_id: int) -> bool:
        cur = await self.db.execute("DELETE FROM hashtag_groups WHERE id = ?", (group_id,))
        return cur.rowcount == 1


class SettingsRepository:
    """Raw key/value storage (JSON-encoded values)."""

    def __init__(self, db: Database) -> None:
        self.db = db

    async def all(self) -> dict[str, Any]:
        rows = await self.db.fetchall("SELECT key, value FROM settings")
        result: dict[str, Any] = {}
        for key, value in rows:
            try:
                result[key] = json.loads(value)
            except (TypeError, ValueError):
                continue
        return result

    async def set_many(self, values: dict[str, Any]) -> None:
        async with self.db.transaction() as tx:
            for key, value in values.items():
                await tx.execute(
                    "INSERT INTO settings (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (key, json.dumps(value)),
                )


class EventRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def log(
        self,
        kind: str,
        message: str,
        *,
        level: str = "info",
        media_id: int | None = None,
        job_id: int | None = None,
    ) -> None:
        await self.db.execute(
            "INSERT INTO events (created_at, level, kind, message, media_id, job_id) "
            "VALUES (?,?,?,?,?,?)",
            (now_iso(), level, kind, message[:1000], media_id, job_id),
        )

    async def recent(
        self, limit: int = 20, offset: int = 0, *, after: str | None = None
    ) -> list[Event]:
        """Newest first; ``after`` (an ISO timestamp) hides older entries."""
        rows = await self.db.fetchall(
            "SELECT * FROM events WHERE (? IS NULL OR created_at > ?) "
            "ORDER BY id DESC LIMIT ? OFFSET ?",
            (after, after, limit, offset),
        )
        return [Event.from_row(r) for r in rows]

    async def delete(self, event_id: int) -> bool:
        """Remove one log entry (V2.3 "dismiss"). Events are a log only: no media, job or
        publication refers to them."""
        cur = await self.db.execute("DELETE FROM events WHERE id = ?", (event_id,))
        return (cur.rowcount or 0) == 1

    async def last_of_kind(self, kind: str) -> Event | None:
        row = await self.db.fetchone(
            "SELECT * FROM events WHERE kind = ? ORDER BY id DESC LIMIT 1", (kind,)
        )
        return Event.from_row(row) if row else None

    async def prune(self, keep: int = 5000) -> None:
        await self.db.execute(
            "DELETE FROM events WHERE id <= "
            "(SELECT id FROM events ORDER BY id DESC LIMIT 1 OFFSET ?)",
            (keep,),
        )


_OPEN_PUB = tuple(sorted(s.value for s in OPEN_PUBLICATION_STATUSES))
_TERMINAL_PUB = (PublicationStatus.PUBLISHED.value, PublicationStatus.FAILED.value)


class OpenPublicationExists(Exception):
    """A video already has an unfinished or unresolved publication."""

    def __init__(self, existing: Publication | None) -> None:
        super().__init__("this video already has a publication in progress")
        self.existing = existing


class AccountBusy(Exception):
    """Another video is being published to the same account right now (V2.4)."""

    def __init__(self, running: Publication) -> None:
        super().__init__("another publication to this account is in progress")
        self.running = running


class ScheduleSuperseded(Exception):
    """The automatic schedule changed (canceled, paused, published manually) before its
    publication could be created; nothing was started (V2.4)."""


class PublicationRepository:
    """Instagram (and future) publications. Each row is one publish attempt of one video."""

    def __init__(self, db: Database) -> None:
        self.db = db

    async def get(self, pub_id: int) -> Publication | None:
        row = await self.db.fetchone("SELECT * FROM publications WHERE id = ?", (pub_id,))
        return Publication.from_row(row) if row else None

    async def require(self, pub_id: int) -> Publication:
        pub = await self.get(pub_id)
        if pub is None:
            raise NotFound(f"publication {pub_id} not found")
        return pub

    async def create(
        self,
        media_id: int,
        *,
        caption: str,
        target: str = "instagram",
        account_id: str | None = None,
        account_name: str | None = None,
        chat_id: int | None = None,
        schedule_id: int | None = None,
    ) -> Publication:
        """Insert a PREPARING row, atomically with the V2.4 safeguards:

        * ``OpenPublicationExists`` if the video already has an open publication. The
          partial unique index ``idx_publications_one_open`` makes this atomic even when
          two button presses race each other.
        * ``AccountBusy`` if another video is being published to the same account: manual
          and automatic publications never run concurrently on one account.
        * With ``schedule_id`` (an automatic publication) the schedule must still be
          CLAIMED, else ``ScheduleSuperseded``; it becomes PUBLISHING in the same
          transaction. Without it (a manual publication) any pending automatic schedule
          of the video is canceled in the same transaction, so it can't publish again.
        """
        now = now_iso()
        origin = "auto" if schedule_id is not None else "manual"
        try:
            async with self.db.transaction() as tx:
                row = await tx.fetchone(
                    "SELECT * FROM publications WHERE target = ? "
                    "AND COALESCE(account_id, '') = COALESCE(?, '') "
                    f"AND status IN ({_placeholders(_RUNNING_PUB)}) AND media_id != ? "
                    "ORDER BY id LIMIT 1",
                    (target, account_id, *_RUNNING_PUB, media_id),
                )
                if row is not None:
                    raise AccountBusy(Publication.from_row(row))
                if schedule_id is not None:
                    claimed = await tx.execute(
                        "UPDATE publish_schedules SET status = 'PUBLISHING', updated_at = ? "
                        "WHERE id = ? AND media_id = ? AND status = 'CLAIMED'",
                        (now, schedule_id, media_id),
                    )
                    if claimed.rowcount != 1:
                        raise ScheduleSuperseded
                cur = await tx.execute(
                    "INSERT INTO publications (media_id, target, account_id, account_name, "
                    "status, caption, chat_id, created_at, updated_at, origin, schedule_id) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        media_id,
                        target,
                        account_id,
                        account_name,
                        PublicationStatus.PREPARING.value,
                        caption,
                        chat_id,
                        now,
                        now,
                        origin,
                        schedule_id,
                    ),
                )
                pub_id = int(cur.lastrowid)  # type: ignore[arg-type]
                if schedule_id is not None:
                    await tx.execute(
                        "UPDATE publish_schedules SET publication_id = ? WHERE id = ?",
                        (pub_id, schedule_id),
                    )
                else:
                    states = (*_CANCELABLE_SCHED, ScheduleStatus.CLAIMED.value)
                    await tx.execute(
                        "UPDATE publish_schedules SET status = 'CANCELED', "
                        "cancel_reason = 'published_manually', updated_at = ?, finished_at = ? "
                        "WHERE media_id = ? AND target = ? "
                        f"AND status IN ({_placeholders(states)})",
                        (now, now, media_id, target, *states),
                    )
        except sqlite3.IntegrityError:
            raise OpenPublicationExists(await self.open_for(media_id, target)) from None
        return await self.require(pub_id)

    async def update(self, pub_id: int, **values: Any) -> Publication:
        if "status" in values:
            values["status"] = PublicationStatus(values["status"]).value
            if values["status"] in _TERMINAL_PUB:
                values.setdefault("finished_at", now_iso())
            else:
                values.setdefault("finished_at", None)
        values["updated_at"] = now_iso()
        sets = ",".join(f"{k} = ?" for k in values)
        await self.db.execute(
            f"UPDATE publications SET {sets} WHERE id = ?", (*values.values(), pub_id)
        )
        return await self.require(pub_id)

    async def transition(
        self, pub_id: int, expected: Iterable[str], target: PublicationStatus, **values: Any
    ) -> Publication | None:
        """Compare-and-set: change status only if it is still one of ``expected``.

        Returns the updated row, or None if another caller changed it first.
        """
        expected = [PublicationStatus(e).value for e in expected]
        values["status"] = target.value
        values["updated_at"] = now_iso()
        if target.value in _TERMINAL_PUB:
            values.setdefault("finished_at", now_iso())
        sets = ",".join(f"{k} = ?" for k in values)
        cur = await self.db.execute(
            f"UPDATE publications SET {sets} WHERE id = ? "
            f"AND status IN ({_placeholders(expected)})",
            (*values.values(), pub_id, *expected),
        )
        return await self.get(pub_id) if cur.rowcount == 1 else None

    async def open_for(self, media_id: int, target: str = "instagram") -> Publication | None:
        row = await self.db.fetchone(
            "SELECT * FROM publications WHERE media_id = ? AND target = ? "
            f"AND status IN ({_placeholders(_OPEN_PUB)}) ORDER BY id DESC LIMIT 1",
            (media_id, target, *_OPEN_PUB),
        )
        return Publication.from_row(row) if row else None

    async def latest_for(self, media_id: int, target: str = "instagram") -> Publication | None:
        row = await self.db.fetchone(
            "SELECT * FROM publications WHERE media_id = ? AND target = ? ORDER BY id DESC LIMIT 1",
            (media_id, target),
        )
        return Publication.from_row(row) if row else None

    async def published_for(self, media_id: int, target: str = "instagram") -> Publication | None:
        row = await self.db.fetchone(
            "SELECT * FROM publications WHERE media_id = ? AND target = ? "
            "AND status = 'PUBLISHED' ORDER BY id DESC LIMIT 1",
            (media_id, target),
        )
        return Publication.from_row(row) if row else None

    async def media_ids_with_open(self) -> set[int]:
        rows = await self.db.fetchall(
            "SELECT DISTINCT media_id FROM publications "
            f"WHERE status IN ({_placeholders(_OPEN_PUB)})",
            _OPEN_PUB,
        )
        return {int(r[0]) for r in rows}

    async def list_by_status(
        self, statuses: Iterable[str], limit: int = 10, offset: int = 0
    ) -> list[Publication]:
        statuses = list(statuses)
        rows = await self.db.fetchall(
            f"SELECT * FROM publications WHERE status IN ({_placeholders(statuses)}) "
            "ORDER BY id DESC LIMIT ? OFFSET ?",
            (*statuses, limit, offset),
        )
        return [Publication.from_row(r) for r in rows]

    async def count_by_status(self, statuses: Iterable[str]) -> int:
        statuses = list(statuses)
        return int(
            await self.db.scalar(
                f"SELECT COUNT(*) FROM publications WHERE status IN ({_placeholders(statuses)})",
                statuses,
            )
            or 0
        )

    async def running(self, target: str = "instagram") -> list[Publication]:
        """Publications still working in this process (not UNCERTAIN)."""
        rows = await self.db.fetchall(
            f"SELECT * FROM publications WHERE target = ? AND status IN "
            f"({_placeholders(_RUNNING_PUB)}) ORDER BY id",
            (target, *_RUNNING_PUB),
        )
        return [Publication.from_row(r) for r in rows]

    async def last_activity_at(self, target: str = "instagram") -> str | None:
        """When RepostKit last published (or started publishing) to ``target``, manual or
        automatic. Failed attempts posted nothing and are ignored. Used for post spacing."""
        return await self.db.scalar(
            "SELECT MAX(COALESCE(published_at, publish_requested_at, created_at)) "
            "FROM publications WHERE target = ? AND status != 'FAILED'",
            (target,),
        )

    async def last_auto(self) -> Publication | None:
        row = await self.db.fetchone(
            "SELECT * FROM publications WHERE origin = 'auto' ORDER BY id DESC LIMIT 1"
        )
        return Publication.from_row(row) if row else None

    async def last_published(self) -> Publication | None:
        row = await self.db.fetchone(
            "SELECT * FROM publications WHERE status = 'PUBLISHED' "
            "ORDER BY published_at DESC, id DESC LIMIT 1"
        )
        return Publication.from_row(row) if row else None


class ChatMessageRepository:
    """Telegram messages RepostKit may tidy up later. Rows never own media or records."""

    def __init__(self, db: Database) -> None:
        self.db = db

    async def record(
        self,
        chat_id: int,
        message_id: int,
        kind: str = "bot",
        *,
        media_id: int | None = None,
        job_id: int | None = None,
        delete_at: datetime | None = None,
    ) -> None:
        """Insert or re-tag a message. Re-tagging keeps the original send time."""
        await self.db.execute(
            "INSERT INTO chat_messages (chat_id, message_id, kind, media_id, job_id, sent_at, "
            "delete_at) VALUES (?,?,?,?,?,?,?) ON CONFLICT(chat_id, message_id) DO UPDATE SET "
            "kind = excluded.kind, media_id = COALESCE(excluded.media_id, media_id), "
            "job_id = COALESCE(excluded.job_id, job_id), "
            "delete_at = COALESCE(excluded.delete_at, delete_at)",
            (
                chat_id,
                message_id,
                kind,
                media_id,
                job_id,
                now_iso(),
                to_iso(delete_at) if delete_at else None,
            ),
        )

    async def get(self, chat_id: int, message_id: int) -> ChatMessage | None:
        row = await self.db.fetchone(
            "SELECT * FROM chat_messages WHERE chat_id = ? AND message_id = ?",
            (chat_id, message_id),
        )
        return ChatMessage.from_row(row) if row else None

    async def due(self, now: datetime, limit: int = 100) -> list[ChatMessage]:
        rows = await self.db.fetchall(
            "SELECT * FROM chat_messages WHERE deleted_at IS NULL AND delete_at IS NOT NULL "
            "AND delete_at <= ? ORDER BY delete_at LIMIT ?",
            (to_iso(now), limit),
        )
        return [ChatMessage.from_row(r) for r in rows]

    async def live(
        self,
        kinds: Iterable[str] | None = None,
        *,
        sent_after: datetime | None = None,
        sent_before: datetime | None = None,
        chat_id: int | None = None,
        limit: int = 1000,
    ) -> list[ChatMessage]:
        clauses = ["deleted_at IS NULL"]
        params: list[Any] = []
        if kinds is not None:
            kinds = list(kinds)
            clauses.append(f"kind IN ({_placeholders(kinds)})")
            params.extend(kinds)
        if sent_after is not None:
            clauses.append("sent_at > ?")
            params.append(to_iso(sent_after))
        if sent_before is not None:
            clauses.append("sent_at <= ?")
            params.append(to_iso(sent_before))
        if chat_id is not None:
            clauses.append("chat_id = ?")
            params.append(chat_id)
        rows = await self.db.fetchall(
            f"SELECT * FROM chat_messages WHERE {' AND '.join(clauses)} ORDER BY id LIMIT ?",
            (*params, limit),
        )
        return [ChatMessage.from_row(r) for r in rows]

    async def mark_deleted(self, chat_id: int, message_id: int) -> None:
        await self.db.execute(
            "UPDATE chat_messages SET deleted_at = ?, delete_at = NULL "
            "WHERE chat_id = ? AND message_id = ?",
            (now_iso(), chat_id, message_id),
        )

    async def counts(self) -> dict[str, int]:
        rows = await self.db.fetchall(
            "SELECT kind, COUNT(*) FROM chat_messages WHERE deleted_at IS NULL GROUP BY kind"
        )
        return {r[0]: int(r[1]) for r in rows}

    async def prune(self, older_than: datetime) -> None:
        """Forget rows Telegram no longer lets a bot delete anyway (older than 48 h)."""
        await self.db.execute("DELETE FROM chat_messages WHERE sent_at < ?", (to_iso(older_than),))


class ScheduleExists(Exception):
    """The video already has an open automatic schedule (V2.4)."""

    def __init__(self, existing: PublishSchedule | None) -> None:
        super().__init__("this video already has an automatic publication schedule")
        self.existing = existing


class ScheduleRepository:
    """Automatic publication schedules (V2.4). Every state change is compare-and-set."""

    def __init__(self, db: Database) -> None:
        self.db = db

    async def get(self, schedule_id: int) -> PublishSchedule | None:
        row = await self.db.fetchone("SELECT * FROM publish_schedules WHERE id = ?", (schedule_id,))
        return PublishSchedule.from_row(row) if row else None

    async def require(self, schedule_id: int) -> PublishSchedule:
        sched = await self.get(schedule_id)
        if sched is None:
            raise NotFound(f"schedule {schedule_id} not found")
        return sched

    async def open_for(self, media_id: int, target: str = "instagram") -> PublishSchedule | None:
        row = await self.db.fetchone(
            "SELECT * FROM publish_schedules WHERE media_id = ? AND target = ? "
            f"AND status IN ({_placeholders(_OPEN_SCHED)}) ORDER BY id DESC LIMIT 1",
            (media_id, target, *_OPEN_SCHED),
        )
        return PublishSchedule.from_row(row) if row else None

    async def latest_for(self, media_id: int, target: str = "instagram") -> PublishSchedule | None:
        row = await self.db.fetchone(
            "SELECT * FROM publish_schedules WHERE media_id = ? AND target = ? "
            "ORDER BY id DESC LIMIT 1",
            (media_id, target),
        )
        return PublishSchedule.from_row(row) if row else None

    async def open_by_media(self, media_ids: Iterable[int]) -> dict[int, PublishSchedule]:
        ids = list(media_ids)
        if not ids:
            return {}
        rows = await self.db.fetchall(
            f"SELECT * FROM publish_schedules WHERE media_id IN ({_placeholders(ids)}) "
            f"AND status IN ({_placeholders(_OPEN_SCHED)}) ORDER BY id",
            (*ids, *_OPEN_SCHED),
        )
        return {int(r["media_id"]): PublishSchedule.from_row(r) for r in rows}

    async def create(
        self,
        media_id: int,
        *,
        origin: str,
        scheduled_at: datetime,
        requested_at: datetime | None = None,
        account_id: str | None,
        account_name: str | None,
        caption_source: str | None,
        job_id: int | None = None,
        status: ScheduleStatus = ScheduleStatus.SCHEDULED,
        hold_reason: str | None = None,
        target: str = "instagram",
    ) -> PublishSchedule:
        """Insert a schedule. Raises ScheduleExists if the video already has an open one.

        The video must be QUEUED (checked in the same transaction)."""
        now = now_iso()
        try:
            async with self.db.transaction() as tx:
                row = await tx.fetchone("SELECT status FROM media_items WHERE id = ?", (media_id,))
                if row is None:
                    raise NotFound(f"media item {media_id} not found")
                if row[0] != MediaStatus.QUEUED.value:
                    raise ValueError("only queued videos can be scheduled for publication")
                cur = await tx.execute(
                    "INSERT INTO publish_schedules (media_id, target, account_id, account_name, "
                    "origin, status, scheduled_at, requested_at, caption_source, authorized_at, "
                    "job_id, hold_reason, created_at, updated_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        media_id,
                        target,
                        account_id,
                        account_name,
                        origin,
                        ScheduleStatus(status).value,
                        to_iso(scheduled_at),
                        to_iso(requested_at or scheduled_at),
                        caption_source,
                        now,
                        job_id,
                        hold_reason,
                        now,
                        now,
                    ),
                )
        except sqlite3.IntegrityError:
            raise ScheduleExists(await self.open_for(media_id, target)) from None
        return await self.require(int(cur.lastrowid))  # type: ignore[arg-type]

    async def transition(
        self,
        schedule_id: int,
        expected: Iterable[str],
        target: ScheduleStatus,
        **values: Any,
    ) -> PublishSchedule | None:
        """Compare-and-set on status. Returns the updated row, or None if it changed first."""
        expected = [ScheduleStatus(e).value for e in expected]
        now = now_iso()
        values["status"] = target.value
        values["updated_at"] = now
        if target in (ScheduleStatus.PUBLISHED, ScheduleStatus.CANCELED):
            values.setdefault("finished_at", now)
        sets = ",".join(f"{k} = ?" for k in values)
        cur = await self.db.execute(
            f"UPDATE publish_schedules SET {sets} WHERE id = ? "
            f"AND status IN ({_placeholders(expected)})",
            (*values.values(), schedule_id, *expected),
        )
        return await self.get(schedule_id) if cur.rowcount == 1 else None

    async def update_if(
        self, schedule_id: int, expected: Iterable[str], **values: Any
    ) -> PublishSchedule | None:
        """Change fields (not the status) only while the status is one of ``expected``."""
        expected = [ScheduleStatus(e).value for e in expected]
        values["updated_at"] = now_iso()
        sets = ",".join(f"{k} = ?" for k in values)
        cur = await self.db.execute(
            f"UPDATE publish_schedules SET {sets} WHERE id = ? "
            f"AND status IN ({_placeholders(expected)})",
            (*values.values(), schedule_id, *expected),
        )
        return await self.get(schedule_id) if cur.rowcount == 1 else None

    async def claim(self, schedule_id: int, now: datetime) -> PublishSchedule | None:
        """Atomically take a due schedule for execution. Only one caller can ever win."""
        cur = await self.db.execute(
            "UPDATE publish_schedules SET status = 'CLAIMED', claimed_at = ?, updated_at = ? "
            "WHERE id = ? AND status = 'SCHEDULED' AND scheduled_at <= ?",
            (to_iso(now), to_iso(now), schedule_id, to_iso(now)),
        )
        return await self.get(schedule_id) if cur.rowcount == 1 else None

    async def claim_upcoming_notice(self, schedule_id: int, now: datetime) -> bool:
        cur = await self.db.execute(
            "UPDATE publish_schedules SET notified_upcoming_at = ? "
            "WHERE id = ? AND status = 'SCHEDULED' AND notified_upcoming_at IS NULL",
            (to_iso(now), schedule_id),
        )
        return cur.rowcount == 1

    async def list_by_status(
        self, statuses: Iterable[str], limit: int = 500, *, due_before: datetime | None = None
    ) -> list[PublishSchedule]:
        statuses = [ScheduleStatus(s).value for s in statuses]
        sql = f"SELECT * FROM publish_schedules WHERE status IN ({_placeholders(statuses)})"
        params: list[Any] = list(statuses)
        if due_before is not None:
            sql += " AND scheduled_at <= ?"
            params.append(to_iso(due_before))
        rows = await self.db.fetchall(sql + " ORDER BY scheduled_at, id LIMIT ?", (*params, limit))
        return [PublishSchedule.from_row(r) for r in rows]

    async def list_open(self, limit: int = 500) -> list[PublishSchedule]:
        return await self.list_by_status(_OPEN_SCHED, limit)

    async def count_by_status(self, statuses: Iterable[str]) -> int:
        statuses = [ScheduleStatus(s).value for s in statuses]
        return int(
            await self.db.scalar(
                "SELECT COUNT(*) FROM publish_schedules "
                f"WHERE status IN ({_placeholders(statuses)})",
                statuses,
            )
            or 0
        )

    async def next_scheduled(self) -> PublishSchedule | None:
        row = await self.db.fetchone(
            "SELECT * FROM publish_schedules WHERE status = 'SCHEDULED' "
            "ORDER BY scheduled_at, id LIMIT 1"
        )
        return PublishSchedule.from_row(row) if row else None

    async def last_slot(self, target: str = "instagram") -> str | None:
        """The latest time an automatic publication is already planned for (post spacing)."""
        return await self.db.scalar(
            "SELECT MAX(scheduled_at) FROM publish_schedules WHERE target = ? "
            "AND status IN ('SCHEDULED', 'PAUSED', 'CLAIMED', 'PUBLISHING')",
            (target,),
        )

    async def cancel_for_media(self, media_id: int, reason: str, target: str = "instagram") -> int:
        now = now_iso()
        cur = await self.db.execute(
            "UPDATE publish_schedules SET status = 'CANCELED', cancel_reason = ?, "
            "updated_at = ?, finished_at = ? WHERE media_id = ? AND target = ? "
            f"AND status IN ({_placeholders(_CANCELABLE_SCHED)})",
            (reason, now, now, media_id, target, *_CANCELABLE_SCHED),
        )
        return int(cur.rowcount or 0)

    async def cancel_pending(self, reason: str, origins: Iterable[str]) -> int:
        """Cancel every not-yet-started schedule created by the given origins."""
        origins = list(origins)
        states = ("SCHEDULED", "PAUSED", "HELD")
        now = now_iso()
        cur = await self.db.execute(
            "UPDATE publish_schedules SET status = 'CANCELED', cancel_reason = ?, "
            f"updated_at = ?, finished_at = ? WHERE status IN ({_placeholders(states)}) "
            f"AND origin IN ({_placeholders(origins)})",
            (reason, now, now, *states, *origins),
        )
        return int(cur.rowcount or 0)
