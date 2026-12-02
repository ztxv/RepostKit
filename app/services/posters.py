"""Larger cover images for the Mini App library (generated on demand, cached on disk).

Telegram thumbnails are capped at 320 px, which looks soft in a two-column grid on a
high-density phone. Posters are ~540 px JPEGs made once from the stored original with
FFmpeg (a single seeked frame — the video is not decoded in full). Without FFmpeg the
regular thumbnail is used instead.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from pathlib import Path

from app.database.models import MediaItem
from app.services.media import MediaTools
from app.services.storage import Storage, StorageError
from app.utils.proc import ProcTimeout, run_process

log = logging.getLogger(__name__)

POSTER_WIDTH = 540
MAX_POSTER_BYTES = 400 * 1024


class PosterService:
    def __init__(self, storage: Storage, media_tools: MediaTools, concurrency: int = 2) -> None:
        self.storage = storage
        self.media_tools = media_tools
        self._sem = asyncio.Semaphore(concurrency)
        self._locks: dict[int, asyncio.Lock] = {}
        self._failed: set[int] = set()

    def cached(self, item: MediaItem) -> Path | None:
        path = self.storage.poster_path(item)
        return path if path is not None and path.is_file() else None

    async def get(self, item: MediaItem) -> Path | None:
        """The poster path, generating it if needed. None if it can't be made."""
        if item.files_deleted or not self.media_tools.ffmpeg:
            return None
        existing = self.cached(item)
        if existing is not None:
            return existing
        if item.id in self._failed:
            return None
        lock = self._locks.setdefault(item.id, asyncio.Lock())
        async with lock:
            existing = self.cached(item)
            if existing is not None:
                return existing
            async with self._sem:
                made = await self._generate(item)
            if made is None:
                self._failed.add(item.id)
            self._locks.pop(item.id, None)
            return made

    async def _generate(self, item: MediaItem) -> Path | None:
        dst = self.storage.poster_path(item)
        if dst is None or not item.original_path:
            return None
        try:
            src = self.storage.resolve(item.original_path)
        except StorageError:
            return None
        if not src.is_file():
            return None
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(dst.stem + ".tmp.jpg")
        at = 1.0 if (item.duration or 0) > 2 else 0.0
        args = [
            str(self.media_tools.ffmpeg),
            "-hide_banner",
            "-nostdin",
            "-y",
            "-loglevel",
            "error",
            "-ss",
            f"{at}",
            "-i",
            str(src),
            "-frames:v",
            "1",
            "-vf",
            f"scale='min({POSTER_WIDTH},iw)':-2",
            "-q:v",
            "6",
            str(tmp),
        ]
        try:
            result = await run_process(args, timeout=60)
        except ProcTimeout:
            tmp.unlink(missing_ok=True)
            return None
        ok = result.returncode == 0 and tmp.is_file() and 0 < tmp.stat().st_size <= MAX_POSTER_BYTES
        if not ok:
            tmp.unlink(missing_ok=True)
            log.debug("Poster for media %s could not be generated", item.id)
            return None
        with contextlib.suppress(OSError):
            tmp.replace(dst)
        return dst if dst.is_file() else None
