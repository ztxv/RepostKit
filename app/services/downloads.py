"""The acquisition pipeline: link → validated, stored, previewable media item.

Every job is persisted before work starts, so nothing is silently lost: failures are
recorded with a sanitised error, interrupted jobs are resumed after a restart, and
transient errors get a small, bounded number of automatic retries.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import shutil
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from app.database import Repositories
from app.database.models import Job, JobStatus, MediaItem
from app.downloaders import (
    DownloadError,
    DownloadRequest,
    ErrorCode,
    LinkParser,
    ParsedLink,
    UnsafeUrl,
    UnsupportedUrl,
    creator_handle,
    platform_name,
)
from app.downloaders.urls import Fetcher, HostResolver
from app.services.captions import CaptionContext, CaptionService
from app.services.media import ALLOWED_EXTENSIONS, MediaError, MediaTools
from app.services.settings import SettingsService
from app.services.storage import Storage, StorageError

log = logging.getLogger(__name__)


class JobObserver(Protocol):
    async def job_updated(self, job: Job, progress: float | None) -> None: ...
    async def job_ready(self, job: Job, item: MediaItem) -> None: ...
    async def job_failed(self, job: Job) -> None: ...
    async def job_duplicate(self, job: Job, existing: MediaItem | None) -> None: ...


class NullObserver:
    async def job_updated(self, job: Job, progress: float | None) -> None:
        return None

    async def job_ready(self, job: Job, item: MediaItem) -> None:
        return None

    async def job_failed(self, job: Job) -> None:
        return None

    async def job_duplicate(self, job: Job, existing: MediaItem | None) -> None:
        return None


@dataclass
class PipelineConfig:
    upload_limit_bytes: int = 50 * 1024 * 1024
    max_file_size_bytes: int = 500 * 1024 * 1024
    download_timeout: float = 300
    ffmpeg_path: str | None = None
    cookies_file: Path | None = None
    max_auto_attempts: int = 3
    max_resume_attempts: int = 5


class DynamicLimiter:
    """A semaphore whose limit is read on every acquire (so Settings changes apply live)."""

    def __init__(self, get_limit: Callable[[], int]) -> None:
        self._get_limit = get_limit
        self._active = 0
        self._cond = asyncio.Condition()

    @property
    def active(self) -> int:
        return self._active

    async def __aenter__(self) -> None:
        async with self._cond:
            await self._cond.wait_for(lambda: self._active < max(1, self._get_limit()))
            self._active += 1

    async def __aexit__(self, *exc: object) -> None:
        async with self._cond:
            self._active -= 1
            self._cond.notify_all()

    async def poke(self) -> None:
        async with self._cond:
            self._cond.notify_all()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class _Duplicate(Exception):
    def __init__(self, existing: MediaItem | None, note: str) -> None:
        super().__init__(note)
        self.existing = existing
        self.note = note


class DownloadService:
    def __init__(
        self,
        *,
        repos: Repositories,
        parser: LinkParser,
        media_tools: MediaTools,
        storage: Storage,
        settings: SettingsService,
        captions: CaptionService,
        config: PipelineConfig,
        observer: JobObserver | None = None,
        redactor: Callable[[str], str] = lambda s: s,
        retry_delays: tuple[float, ...] = (10, 30),
        fetch: Fetcher | None = None,
        resolve_host: HostResolver | None = None,
    ) -> None:
        self.repos = repos
        self.parser = parser
        self.media_tools = media_tools
        self.storage = storage
        self.settings = settings
        self.captions = captions
        self.config = config
        self.observer: JobObserver = observer or NullObserver()
        self.redact = redactor
        self.retry_delays = retry_delays
        self.fetch = fetch
        self.resolve_host = resolve_host
        self.limiter = DynamicLimiter(lambda: self.settings.current.max_concurrent_downloads)
        self._tasks: dict[int, asyncio.Task[None]] = {}
        # V2.4: decides and performs automatic-publishing enrollment (AutomationService).
        self.automation: Any = None

    # ---- public API ----------------------------------------------------------------------

    async def find_in_flight(self, link: ParsedLink) -> Job | None:
        return await self.repos.jobs.find_active_duplicate(
            0, link.platform, link.source_id, link.canonical_url
        )

    async def submit(self, link: ParsedLink, chat_id: int | None, force: bool = False) -> Job:
        """Accept a link. The automatic-publishing decision (V2.4) is made here, once, from
        the settings in force at acceptance, and stored on the job."""
        enrollment = self.automation.enrollment_for_new_link() if self.automation else None
        job = await self.repos.jobs.create(
            link.original_url,
            platform=link.platform,
            canonical_url=link.canonical_url,
            source_id=link.source_id,
            chat_id=chat_id,
            force=force,
            auto_publish=enrollment,
        )
        return job

    def start(self, job_id: int) -> None:
        if job_id in self._tasks and not self._tasks[job_id].done():
            return
        task = asyncio.create_task(self._run(job_id), name=f"job-{job_id}")
        self._tasks[job_id] = task
        task.add_done_callback(lambda t, jid=job_id: self._tasks.pop(jid, None))

    async def retry(self, job_id: int, *, force: bool | None = None) -> bool:
        if not await self.repos.jobs.reset_for_retry(job_id, force=force):
            return False
        await self.repos.events.log("retry", f"Retrying job #{job_id}", job_id=job_id)
        self.start(job_id)
        return True

    async def dismiss(self, job_id: int) -> bool:
        job = await self.repos.jobs.get(job_id)
        if job is None or job.is_active:
            return False
        if job.job_status in (JobStatus.FAILED, JobStatus.DUPLICATE):
            await self.repos.jobs.update(job_id, status=JobStatus.DISMISSED)
        return True

    async def dismiss_all(self) -> int:
        """Dismiss every failed/duplicate job (the "unread" failures), in one step."""
        return await self.repos.jobs.dismiss_finished()

    async def resume_interrupted(self) -> int:
        """Restart jobs that were mid-flight when the app stopped (bounded)."""
        self.storage.cleanup_temp(active_job_ids=set())
        resumed = 0
        for job in await self.repos.jobs.active():
            if job.attempts >= self.config.max_resume_attempts:
                await self._fail(
                    job.id,
                    DownloadError(
                        ErrorCode.INTERNAL,
                        "job was interrupted too many times",
                        message="This job was interrupted repeatedly and was stopped.",
                    ),
                )
                continue
            await self.repos.jobs.update(job.id, status=JobStatus.RECEIVED)
            self.start(job.id)
            resumed += 1
        if resumed:
            log.info("Resumed %d interrupted job(s)", resumed)
        return resumed

    @property
    def active_task_count(self) -> int:
        return sum(1 for t in self._tasks.values() if not t.done())

    async def wait_idle(self) -> None:
        while self._tasks:
            await asyncio.gather(*list(self._tasks.values()), return_exceptions=True)

    async def shutdown(self) -> None:
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    # ---- pipeline ------------------------------------------------------------------------

    async def _run(self, job_id: int) -> None:
        for attempt in range(1, self.config.max_auto_attempts + 1):
            async with self.limiter:
                job = await self.repos.jobs.get(job_id)
                if job is None or job.job_status != JobStatus.RECEIVED:
                    return
                await self.repos.jobs.increment_attempts(job_id)
                try:
                    await self._process(job)
                    return
                except _Duplicate as dup:
                    await self._mark_duplicate(job_id, dup)
                    return
                except DownloadError as exc:
                    error: DownloadError = exc
                except UnsupportedUrl as exc:
                    error = DownloadError(ErrorCode.UNSUPPORTED, str(exc))
                except UnsafeUrl as exc:
                    error = DownloadError(ErrorCode.UNSAFE_URL, str(exc))
                except StorageError as exc:
                    error = DownloadError(ErrorCode.STORAGE, str(exc))
                except OSError as exc:
                    error = DownloadError(ErrorCode.STORAGE, f"{exc}\n{traceback.format_exc()}")
                except asyncio.CancelledError:
                    raise  # stays active in the DB → resumed on next start
                except Exception as exc:
                    log.exception("Job %s crashed", job_id)
                    error = DownloadError(ErrorCode.INTERNAL, f"{exc!r}\n{traceback.format_exc()}")
                finally:
                    self.storage.remove_job_dir(job_id)

            if error.transient and attempt < self.config.max_auto_attempts:
                delay = self.retry_delays[min(attempt - 1, len(self.retry_delays) - 1)]
                job = await self.repos.jobs.update(
                    job_id,
                    status=JobStatus.RECEIVED,
                    error_code=error.code.value,
                    error_message=f"{error.message} Retrying automatically…",
                    error_detail=self.redact(error.detail)[-8000:],
                )
                log.info(
                    "Job %s transient failure (%s); retry %d in %ss",
                    job_id,
                    error.code,
                    attempt,
                    delay,
                )
                await self._notify("job_updated", job, None)
                await asyncio.sleep(delay)
                continue
            await self._fail(job_id, error)
            return

    async def _process(self, job: Job) -> None:
        jobs = self.repos.jobs
        settings = self.settings.current
        dedup = settings.duplicate_detection and not job.force
        job = await self._status(job.id, JobStatus.RETRIEVING)

        link = self.parser.parse(job.canonical_url or job.url)
        if link.needs_resolution:
            link = await self.parser.resolve(link, self.fetch, self.resolve_host)
            job = await jobs.update(
                job.id, canonical_url=link.canonical_url, source_id=link.source_id
            )
        if dedup:
            await self._check_duplicates(job, link.platform, link.source_id, link.canonical_url)

        adapter = self.parser.adapter_for(link.platform)
        workdir = self.storage.job_dir(job.id)
        state = {"downloading": False, "last": -1.0}

        async def on_progress(done: int, total: int | None) -> None:
            nonlocal job
            if not state["downloading"]:
                state["downloading"] = True
                job = await self._status(job.id, JobStatus.DOWNLOADING)
            fraction = (done / total) if total else None
            if fraction is not None and fraction - state["last"] >= 0.1:
                state["last"] = fraction
                await self._notify("job_updated", job, min(fraction, 1.0))

        result = await adapter.download(
            DownloadRequest(
                url=link.canonical_url,
                workdir=workdir,
                quality=settings.download_quality,
                max_bytes=self.config.max_file_size_bytes,
                timeout=self.config.download_timeout,
                ffmpeg_path=self.config.ffmpeg_path,
                cookies_file=self.config.cookies_file,
            ),
            on_progress,
        )

        job = await self._status(job.id, JobStatus.PROCESSING)
        source_id = link.source_id or result.source_id
        if dedup and source_id and not link.source_id:
            await self._check_duplicates(job, link.platform, source_id, link.canonical_url)

        path = result.file_path
        if path.suffix.lower() not in ALLOWED_EXTENSIONS:
            raise DownloadError(ErrorCode.INVALID_MEDIA, f"unexpected file type {path.suffix!r}")
        size = path.stat().st_size
        if size > self.config.max_file_size_bytes:
            raise DownloadError(ErrorCode.TOO_LARGE, f"file is {size} bytes")
        info = await self.media_tools.validate(path)
        sha = await asyncio.to_thread(sha256_file, path)
        if dedup:
            existing = await self.repos.media.find_by_sha256(sha)
            if existing:
                raise _Duplicate(existing, "identical file already stored")

        created: list[Path] = []
        try:
            original = self.storage.originals / self.storage.new_media_name(path.suffix)
            await asyncio.to_thread(shutil.move, str(path), str(original))
            created.append(original)

            job = await self._status(job.id, JobStatus.PREVIEWING)
            thumb_path: Path | None = self.storage.thumbnails / (original.stem + ".jpg")
            if await self.media_tools.make_thumbnail(original, thumb_path, info):  # type: ignore[arg-type]
                created.append(thumb_path)  # type: ignore[arg-type]
            else:
                thumb_path = None

            playable = self.media_tools.is_telegram_playable(info, original) or (
                not self.media_tools.can_probe and original.suffix.lower() == ".mp4"
            )
            preview_path: Path | None = None
            preview_size: int | None = None
            preview_note: str | None = None
            if not playable or size > self.config.upload_limit_bytes:
                candidate = self.storage.previews / (original.stem + ".preview.mp4")
                try:
                    preview_size = await self.media_tools.make_preview(
                        original,
                        candidate,
                        info,
                        self.config.upload_limit_bytes,
                        settings.preview_quality,
                    )
                    preview_path = candidate
                    created.append(candidate)
                except MediaError as exc:
                    preview_note = exc.message
                    log.warning("Preview for job %s failed: %s", job.id, self.redact(exc.detail))

            caption = await self.captions.initial_caption(
                CaptionContext(
                    result.creator,
                    link.platform,
                    link.canonical_url,
                    result.caption,
                    result.community,
                )
            )
            item = await self.repos.media.create(
                platform=link.platform,
                source_id=source_id,
                original_url=job.url,
                canonical_url=link.canonical_url,
                creator=result.creator,
                original_caption=result.caption,
                caption=caption,
                duration=info.duration or result.duration,
                width=info.width or result.width,
                height=info.height or result.height,
                file_size=size,
                video_codec=info.video_codec,
                audio_codec=info.audio_codec,
                container=info.container,
                sha256=sha,
                original_path=self.storage.rel(original),
                preview_path=self.storage.rel(preview_path) if preview_path else None,
                preview_size=preview_size,
                thumbnail_path=self.storage.rel(thumb_path) if thumb_path else None,
                preview_note=preview_note,
                job_id=job.id,
                media_count=result.extra.get("media_count"),
                community=result.community,
            )
        except BaseException:
            for p in created:
                with contextlib.suppress(OSError):
                    p.unlink(missing_ok=True)
            raise

        job = await jobs.update(
            job.id,
            status=JobStatus.DONE,
            media_id=item.id,
            error_code=None,
            error_message=None,
            error_detail=None,
        )
        await self.repos.events.log(
            "collected",
            f"Collected {platform_name(item.platform)} video #{item.id}"
            + (f" by {creator_handle(item.platform, item.creator)}" if item.creator else ""),
            media_id=item.id,
            job_id=job.id,
        )
        if self.automation is not None and job.auto_publish:
            await self.automation.enroll(job, item)  # never raises
            item = await self.repos.media.require(item.id)
        await self._notify("job_ready", job, item)

    async def _check_duplicates(
        self, job: Job, platform: str, source_id: str | None, canonical_url: str
    ) -> None:
        existing = await self.repos.media.find_duplicate(platform, source_id, canonical_url)
        if existing:
            raise _Duplicate(existing, "already in the library")
        other = await self.repos.jobs.find_active_duplicate(
            job.id, platform, source_id, canonical_url
        )
        if other and other.id < job.id:
            raise _Duplicate(None, f"already being processed as job #{other.id}")

    async def _status(self, job_id: int, status: JobStatus) -> Job:
        job = await self.repos.jobs.update(job_id, status=status)
        await self._notify("job_updated", job, None)
        return job

    async def _mark_duplicate(self, job_id: int, dup: _Duplicate) -> None:
        job = await self.repos.jobs.update(
            job_id,
            status=JobStatus.DUPLICATE,
            duplicate_of=dup.existing.id if dup.existing else None,
            error_message=dup.note,
        )
        await self._notify("job_duplicate", job, dup.existing)

    async def _fail(self, job_id: int, error: DownloadError) -> None:
        detail = self.redact(error.detail or "")[-8000:]
        job = await self.repos.jobs.update(
            job_id,
            status=JobStatus.FAILED,
            error_code=error.code.value,
            error_message=error.message,
            error_detail=detail,
        )
        await self.repos.events.log(
            "job_failed",
            f"Job #{job_id} failed ({platform_name(job.platform)}): {error.code.value}",
            level="error",
            job_id=job_id,
        )
        log.warning("Job %s failed: %s %s", job_id, error.code, error.message)
        await self._notify("job_failed", job)

    async def _notify(self, method: str, *args: object) -> None:
        try:
            await getattr(self.observer, method)(*args)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Observer %s failed", method)
