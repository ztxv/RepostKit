"""Live job progress for the Mini App, plus an observer fan-out.

The download pipeline reports progress to a single ``JobObserver`` (the Telegram presenter
in V1). ``ObserverFanout`` lets several observers listen without changing the pipeline, and
``ProgressTracker`` keeps the latest *real* download fraction per job in memory. Progress is
only recorded when the platform reported a total size — it is never estimated.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from app.database.models import Job, MediaItem

log = logging.getLogger(__name__)


class ProgressTracker:
    def __init__(self) -> None:
        self._progress: dict[int, float] = {}
        self.version = 0

    def get(self, job_id: int) -> float | None:
        return self._progress.get(job_id)

    def _bump(self) -> None:
        self.version += 1

    async def job_updated(self, job: Job, progress: float | None) -> None:
        if progress is not None:
            self._progress[job.id] = max(0.0, min(1.0, progress))
        elif not job.is_active:
            self._progress.pop(job.id, None)
        self._bump()

    async def job_ready(self, job: Job, item: MediaItem) -> None:
        self._progress.pop(job.id, None)
        self._bump()

    async def job_failed(self, job: Job) -> None:
        self._progress.pop(job.id, None)
        self._bump()

    async def job_duplicate(self, job: Job, existing: MediaItem | None) -> None:
        self._progress.pop(job.id, None)
        self._bump()


class ObserverFanout:
    """Forwards every observer call to each target; one failing target never blocks others."""

    def __init__(self, *targets: Any) -> None:
        self.targets = [t for t in targets if t is not None]

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)

        async def call(*args: Any) -> None:
            for target in self.targets:
                method = getattr(target, name, None)
                if method is None:
                    continue
                try:
                    await method(*args)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    log.exception("Observer %s.%s failed", type(target).__name__, name)

        return call
