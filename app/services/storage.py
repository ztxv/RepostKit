"""Data directory layout, path confinement, usage reporting and cleanup.

Layout::

    data/
      repostkit.db
      media/originals/   untouched downloaded files
      media/previews/    Telegram-sized derivatives
      media/thumbnails/  JPEG covers (≤320 px, Telegram's limit)
      media/posters/     larger JPEG covers for the Mini App (generated on demand, V2)
      temp/              per-job working directories
      logs/
"""

from __future__ import annotations

import contextlib
import logging
import shutil
import time
import uuid
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from app.database.models import MediaItem, MediaStatus
from app.database.repositories import EventRepository, MediaRepository, PublicationRepository
from app.services.settings import SettingsService
from app.utils.text import fmt_size
from app.utils.timeutil import utcnow

log = logging.getLogger(__name__)

# Statuses whose files may be removed by retention cleanup. Pending, approved and queued
# videos are never auto-deleted, and saved (⭐) videos are always kept.
RETENTION_ELIGIBLE = (MediaStatus.REJECTED.value, MediaStatus.MARKED_PUBLISHED.value)


class StorageError(Exception):
    pass


@dataclass
class Usage:
    originals: int
    previews: int
    thumbnails: int
    temp: int
    logs: int
    database: int
    free: int | None

    @property
    def media_total(self) -> int:
        return self.originals + self.previews + self.thumbnails

    @property
    def total(self) -> int:
        return self.media_total + self.temp + self.logs + self.database


def _dir_size(path: Path) -> int:
    total = 0
    if not path.exists():
        return 0
    for p in path.rglob("*"):
        try:
            if p.is_file():
                total += p.stat().st_size
        except OSError:
            continue
    return total


class Storage:
    def __init__(self, data_dir: Path) -> None:
        self.root = data_dir.expanduser().resolve()
        self.media = self.root / "media"
        self.originals = self.media / "originals"
        self.previews = self.media / "previews"
        self.thumbnails = self.media / "thumbnails"
        self.posters = self.media / "posters"
        self.temp = self.root / "temp"
        self.logs = self.root / "logs"
        self.db_path = self.root / "repostkit.db"
        self.heartbeat = self.root / "heartbeat"

    def ensure_dirs(self) -> None:
        for d in (
            self.originals,
            self.previews,
            self.thumbnails,
            self.posters,
            self.temp,
            self.logs,
        ):
            d.mkdir(parents=True, exist_ok=True)

    # ---- path safety -------------------------------------------------------------------

    def resolve(self, relative: str) -> Path:
        """Resolve a stored relative path, refusing anything outside the data directory."""
        # Stored paths are always POSIX-style relative paths produced by rel().
        if not relative or any(ch in relative for ch in ("\x00", "\\", ":")):
            raise StorageError("empty or invalid path")
        candidate = Path(relative)
        if candidate.is_absolute() or candidate.drive:
            raise StorageError("absolute paths are not allowed")
        path = (self.root / candidate).resolve()
        if not path.is_relative_to(self.root):
            raise StorageError("path escapes the data directory")
        return path

    def rel(self, path: Path) -> str:
        resolved = path.resolve()
        if not resolved.is_relative_to(self.root):
            raise StorageError("path is outside the data directory")
        return resolved.relative_to(self.root).as_posix()

    def new_media_name(self, suffix: str) -> str:
        return f"{utcnow():%Y%m%d}-{uuid.uuid4().hex[:12]}{suffix.lower()}"

    # ---- temp --------------------------------------------------------------------------

    def job_dir(self, job_id: int) -> Path:
        path = self.temp / f"job-{int(job_id)}"
        if path.exists():
            shutil.rmtree(path, ignore_errors=True)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def remove_job_dir(self, job_id: int) -> None:
        shutil.rmtree(self.temp / f"job-{int(job_id)}", ignore_errors=True)

    def cleanup_temp(self, active_job_ids: set[int], min_age_seconds: float = 0) -> tuple[int, int]:
        """Delete temp entries not owned by active jobs. Returns (entries removed, bytes)."""
        removed = freed = 0
        if not self.temp.exists():
            return 0, 0
        now = time.time()
        for entry in self.temp.iterdir():
            if entry.name.startswith("job-"):
                try:
                    if int(entry.name[4:]) in active_job_ids:
                        continue
                except ValueError:
                    pass
            try:
                if now - entry.stat().st_mtime < min_age_seconds:
                    continue
                size = _dir_size(entry) if entry.is_dir() else entry.stat().st_size
                if entry.is_dir():
                    shutil.rmtree(entry)
                else:
                    entry.unlink()
            except OSError as exc:
                log.warning("Could not remove temp entry %s: %s", entry.name, exc)
                continue
            removed += 1
            freed += size
        return removed, freed

    # ---- media files -------------------------------------------------------------------

    def poster_path(self, item: MediaItem) -> Path | None:
        """Where the Mini App poster for ``item`` lives (derived from the original's name)."""
        if not item.original_path:
            return None
        stem = Path(item.original_path).stem
        if not stem or not all(ch.isalnum() or ch in "-_" for ch in stem):
            return None
        return self.posters / f"{stem}.jpg"

    def delete_item_files(self, item: MediaItem) -> int:
        freed = 0
        poster = self.poster_path(item)
        if poster is not None:
            try:
                if poster.is_file():
                    freed += poster.stat().st_size
                    poster.unlink()
            except OSError as exc:
                log.warning("Could not delete poster for media %s: %s", item.id, exc)
        for rel in (item.original_path, item.preview_path, item.thumbnail_path):
            if not rel:
                continue
            try:
                path = self.resolve(rel)
            except StorageError as exc:
                log.error("Refusing to delete %r for media %s: %s", rel, item.id, exc)
                continue
            try:
                if path.is_file():
                    freed += path.stat().st_size
                    path.unlink()
            except OSError as exc:
                log.warning("Could not delete %s: %s", rel, exc)
        return freed

    def usage(self) -> Usage:
        db_size = (
            sum(p.stat().st_size for p in self.root.glob("repostkit.db*") if p.is_file())
            if self.root.exists()
            else 0
        )
        try:
            free = shutil.disk_usage(self.root).free
        except OSError:
            free = None
        return Usage(
            originals=_dir_size(self.originals),
            previews=_dir_size(self.previews),
            thumbnails=_dir_size(self.thumbnails) + _dir_size(self.posters),
            temp=_dir_size(self.temp),
            logs=_dir_size(self.logs),
            database=db_size,
            free=free,
        )

    def check_writable(self) -> tuple[bool, str]:
        probe = self.temp / f".write-test-{uuid.uuid4().hex[:8]}"
        try:
            self.temp.mkdir(parents=True, exist_ok=True)
            probe.write_bytes(b"ok")
            probe.unlink()
        except OSError as exc:
            return False, str(exc)
        return True, "writable"

    def touch_heartbeat(self) -> None:
        with contextlib.suppress(OSError):
            self.heartbeat.write_text(str(int(time.time())), encoding="ascii")


class CleanupService:
    def __init__(
        self,
        storage: Storage,
        media: MediaRepository,
        events: EventRepository,
        settings: SettingsService,
        publications: PublicationRepository | None = None,
    ) -> None:
        self.storage = storage
        self.media = media
        self.events = events
        self.settings = settings
        self.publications = publications

    async def retention_preview(self) -> tuple[list[MediaItem], int]:
        days = self.settings.current.retention_days
        if days <= 0:
            return [], 0
        cutoff = utcnow() - timedelta(days=days)
        items = await self.media.retention_candidates(cutoff, RETENTION_ELIGIBLE)
        size = 0
        for item in items:
            for rel in (item.original_path, item.preview_path, item.thumbnail_path):
                if not rel:
                    continue
                try:
                    path = self.storage.resolve(rel)
                    size += path.stat().st_size if path.is_file() else 0
                except (StorageError, OSError):
                    continue
        return items, size

    async def run_retention(self) -> tuple[int, int]:
        """Discard expired, unsaved, rejected/published videos. Returns (count, bytes freed)."""
        items, _ = await self.retention_preview()
        count = freed = 0
        for item in items:
            # Re-checked atomically: skips items saved/requeued since the preview.
            if not await self.media.expire_for_retention(item.id, RETENTION_ELIGIBLE):
                continue
            freed += self.storage.delete_item_files(item)
            await self.media.mark_files_deleted(item.id)
            count += 1
        if count:
            await self.events.log(
                "cleanup", f"Retention cleanup removed {count} video(s), freed {fmt_size(freed)}"
            )
        return count, freed

    async def finish_interrupted_discards(self) -> int:
        """Complete file deletion for items already recorded as discarded.

        Discarding records the new state first, then deletes files. If the process stopped
        in between, the record says DISCARDED while files may remain; this finishes the job
        so the database and the disk agree. Only DISCARDED items are ever touched.
        """
        count = 0
        for item in await self.media.discarded_with_files():
            self.storage.delete_item_files(item)
            await self.media.mark_files_deleted(item.id)
            count += 1
        if count:
            log.info("Finished %d interrupted discard(s)", count)
        return count

    async def discard(self, media_id: int, reason: str = "user") -> MediaItem:
        """User discard: persist the state change first, then delete files."""
        if self.publications is not None and await self.publications.open_for(media_id):
            raise ValueError(
                "this video is being published to Instagram — wait for the result first"
            )
        item = await self.media.transition(media_id, MediaStatus.DISCARDED, reason=reason)
        self.storage.delete_item_files(item)
        await self.media.mark_files_deleted(media_id)
        await self.events.log("discarded", f"Discarded video #{media_id}", media_id=media_id)
        return await self.media.require(media_id)
