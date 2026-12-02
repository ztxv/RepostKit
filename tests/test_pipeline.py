"""Download pipeline (mocked platform, real FFmpeg): jobs, retries, recovery, duplicates."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from app.database import JobStatus, MediaStatus
from app.downloaders import (
    DownloadError,
    DownloadRequest,
    DownloadResult,
    ErrorCode,
    LinkParser,
    TikTokAdapter,
)
from app.services.downloads import DownloadService, PipelineConfig
from app.utils.redact import redact
from tests.conftest import make_video, requires_ffmpeg

pytestmark = requires_ffmpeg

URL = "https://www.tiktok.com/@creator/video/7301234567890123456"


class FakeTikTok(TikTokAdapter):
    """Real TikTok URL parsing, scripted downloads."""

    def __init__(self, video: Path) -> None:
        super().__init__()
        self.video = video
        self.script: list[DownloadError | None] = []
        self.calls = 0

    async def download(self, request: DownloadRequest, progress=None) -> DownloadResult:
        self.calls += 1
        outcome = self.script.pop(0) if self.script else None
        if outcome is not None:
            raise outcome
        if progress:
            await progress(50, 100)
            await progress(100, 100)
        target = request.workdir / f"media{self.video.suffix}"
        shutil.copyfile(self.video, target)
        return DownloadResult(
            file_path=target,
            source_id="7301234567890123456",
            creator="creator",
            caption="hello world",
            duration=2,
            width=320,
            height=568,
        )


class RecordingObserver:
    def __init__(self) -> None:
        self.events: list[tuple[str, object]] = []

    async def job_updated(self, job, progress):
        self.events.append(("updated", job.status))

    async def job_ready(self, job, item):
        self.events.append(("ready", item.id))

    async def job_failed(self, job):
        self.events.append(("failed", job.error_code))

    async def job_duplicate(self, job, existing):
        self.events.append(("duplicate", existing.id if existing else None))

    def kinds(self) -> list[str]:
        return [k for k, _ in self.events]


@pytest.fixture
def video(tmp_path) -> Path:
    return make_video(tmp_path / "src.mp4", seconds=2)


@pytest.fixture
def adapter(video) -> FakeTikTok:
    return FakeTikTok(video)


@pytest.fixture
def observer() -> RecordingObserver:
    return RecordingObserver()


@pytest.fixture
async def service(repos, settings, storage, captions, media_tools, adapter, observer):
    await captions.seed_defaults()
    svc = DownloadService(
        repos=repos,
        parser=LinkParser([adapter]),
        media_tools=media_tools,
        storage=storage,
        settings=settings,
        captions=captions,
        config=PipelineConfig(upload_limit_bytes=50 * 1024 * 1024),
        observer=observer,
        redactor=redact,
        retry_delays=(0, 0),
    )
    yield svc
    await svc.shutdown()


async def run_job(service: DownloadService, url: str = URL, force: bool = False):
    link = service.parser.parse(url)
    job = await service.submit(link, chat_id=1, force=force)
    service.start(job.id)
    await service.wait_idle()
    return await service.repos.jobs.require(job.id)


async def test_successful_job_creates_pending_item(service, repos, storage, observer):
    job = await run_job(service)
    assert job.job_status == JobStatus.DONE and job.attempts == 1
    item = await repos.media.require(job.media_id)
    assert item.media_status == MediaStatus.PENDING_REVIEW
    assert item.creator == "creator" and item.source_id == "7301234567890123456"
    assert item.caption == "Credit: @creator"  # seeded default preset
    assert item.video_codec == "h264" and item.sha256 and len(item.sha256) == 64
    assert item.preview_path is None  # small, playable original is sent as-is
    assert (storage.root / item.original_path).is_file()
    assert item.thumbnail_path and (storage.root / item.thumbnail_path).is_file()
    assert not any(storage.temp.iterdir())  # temp cleaned
    kinds = observer.kinds()
    assert kinds[-1] == "ready"
    statuses = list(dict.fromkeys(s for k, s in observer.events if k == "updated"))
    assert statuses == ["RETRIEVING", "DOWNLOADING", "PROCESSING", "PREVIEWING"]


async def test_duplicate_by_source_id_and_url(service, repos, observer, adapter):
    first = await run_job(service)
    second = await run_job(
        service, "https://www.tiktok.com/@creator/video/7301234567890123456?_r=1"
    )
    assert second.job_status == JobStatus.DUPLICATE
    assert second.duplicate_of == first.media_id
    assert adapter.calls == 1  # no second download
    assert observer.events[-1] == ("duplicate", first.media_id)
    assert await repos.media.count() == 1


async def test_duplicate_by_file_hash(service, repos, adapter):
    first = await run_job(service)
    # Same bytes, but the platform reports a different ID/URL.
    other = await run_job(service, "https://www.tiktok.com/@someone/video/7399999999999999999")
    assert other.job_status == JobStatus.DUPLICATE
    assert other.duplicate_of == first.media_id
    assert adapter.calls == 2


async def test_forced_reprocessing_and_discarded_items(service, repos):
    first = await run_job(service)
    forced = await run_job(service, force=True)
    assert forced.job_status == JobStatus.DONE and forced.media_id != first.media_id
    # Discarded items no longer count as duplicates.
    for mid in (first.media_id, forced.media_id):
        await repos.media.transition(mid, MediaStatus.DISCARDED)
    again = await run_job(service)
    assert again.job_status == JobStatus.DONE


async def test_duplicate_detection_can_be_disabled(service, settings):
    await run_job(service)
    await settings.update(duplicate_detection=False)
    assert (await run_job(service)).job_status == JobStatus.DONE


async def test_transient_errors_retry_with_bound(service, adapter, observer):
    adapter.script = [
        DownloadError(ErrorCode.NETWORK, "boom"),
        DownloadError(ErrorCode.TIMEOUT, "slow"),
    ]
    job = await run_job(service)
    assert job.job_status == JobStatus.DONE
    assert job.attempts == 3 and adapter.calls == 3

    adapter.script = [DownloadError(ErrorCode.NETWORK, "x")] * 5
    job = await run_job(service, "https://www.tiktok.com/@a/video/7311111111111111111")
    assert job.job_status == JobStatus.FAILED
    assert job.attempts == 3  # bounded: max_auto_attempts
    assert job.error_code == "NETWORK"


async def test_permanent_error_fails_immediately_and_keeps_url(service, adapter, observer, repos):
    adapter.script = [
        DownloadError(ErrorCode.PRIVATE, "ERROR: private video\nCookie: sessionid=SECRET123")
    ]
    job = await run_job(service)
    assert job.job_status == JobStatus.FAILED and job.attempts == 1
    assert job.url == URL
    assert job.error_message and "private" in job.error_message.lower()
    assert "SECRET123" not in (job.error_detail or "")  # credentials redacted before storage
    assert observer.events[-1] == ("failed", "PRIVATE")
    events = await repos.events.recent(5)
    assert any(e.kind == "job_failed" for e in events)


async def test_manual_retry_recovers_failed_job(service, adapter):
    adapter.script = [DownloadError(ErrorCode.EXTRACTION_FAILED, "upstream changed")]
    job = await run_job(service)
    assert job.job_status == JobStatus.FAILED
    assert await service.retry(job.id)
    await service.wait_idle()
    job = await service.repos.jobs.require(job.id)
    assert job.job_status == JobStatus.DONE and job.error_code is None
    assert not await service.retry(job.id)  # DONE jobs can't be retried


async def test_dismiss(service, adapter):
    adapter.script = [DownloadError(ErrorCode.NOT_FOUND, "gone")]
    job = await run_job(service)
    assert await service.dismiss(job.id)
    assert (await service.repos.jobs.require(job.id)).job_status == JobStatus.DISMISSED


async def test_interrupted_jobs_resume_after_restart(service, repos, storage):
    link = service.parser.parse(URL)
    job = await service.submit(link, chat_id=1)
    await repos.jobs.update(job.id, status=JobStatus.DOWNLOADING)  # simulate a crash mid-download
    leftover = storage.job_dir(job.id) / "media.mp4.part"
    leftover.write_bytes(b"partial")
    assert await service.resume_interrupted() == 1
    await service.wait_idle()
    job = await repos.jobs.require(job.id)
    assert job.job_status == JobStatus.DONE
    assert not leftover.exists()


async def test_resume_gives_up_after_repeated_interruptions(service, repos):
    job = await service.submit(service.parser.parse(URL), chat_id=1)
    await repos.jobs.update(job.id, status=JobStatus.PROCESSING, attempts=99)
    assert await service.resume_interrupted() == 0
    job = await repos.jobs.require(job.id)
    assert job.job_status == JobStatus.FAILED and job.error_code == "INTERNAL"


async def test_unsupported_short_link_failure_is_recorded(service, adapter):
    async def fetch(url):
        return 302, "https://www.youtube.com/watch?v=x"

    async def dns(host):
        return ["93.184.216.34"]

    service.fetch, service.resolve_host = fetch, dns
    job = await run_job(service, "https://vm.tiktok.com/ZMabc123/")
    assert job.job_status == JobStatus.FAILED and job.error_code == "UNSAFE_URL"
    assert adapter.calls == 0


async def test_oversized_original_gets_preview(service, repos, storage, tmp_path, adapter):
    adapter.video = make_video(
        tmp_path / "large.mp4",
        seconds=4,
        size="720x1280",
        extra=["-b:v", "4M", "-maxrate", "4M", "-bufsize", "8M"],
    )
    original_size = adapter.video.stat().st_size
    service.config.upload_limit_bytes = original_size // 2
    job = await run_job(service)
    item = await repos.media.require(job.media_id)
    assert item.file_size == original_size
    assert item.preview_path and 0 < item.preview_size <= original_size // 2
    assert (storage.root / item.original_path).stat().st_size == original_size  # original preserved


async def test_unplayable_codec_gets_compatible_preview(service, repos, tmp_path, adapter):
    adapter.video = make_video(
        tmp_path / "v.webm",
        vcodec="libvpx-vp9",
        acodec="libopus",
        extra=["-b:v", "300k", "-deadline", "realtime"],
    )
    job = await run_job(service)
    item = await repos.media.require(job.media_id)
    assert item.video_codec == "vp9"
    assert item.original_path.endswith(".webm")
    assert item.preview_path and item.preview_path.endswith(".preview.mp4")


async def test_preview_failure_keeps_original_with_note(service, repos, tmp_path, adapter):
    adapter.video = make_video(tmp_path / "long.mp4", seconds=6)
    service.config.upload_limit_bytes = 10_000  # impossible to fit
    job = await run_job(service)
    item = await repos.media.require(job.media_id)
    assert job.job_status == JobStatus.DONE
    assert item.preview_path is None and item.preview_note
    assert item.original_path


async def test_invalid_download_is_rejected(service, adapter, tmp_path, storage, repos):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video" * 500)
    adapter.video = bad
    job = await run_job(service)
    assert job.job_status == JobStatus.FAILED and job.error_code == "INVALID_MEDIA"
    assert await repos.media.count() == 0
    assert not any(storage.originals.iterdir())


async def test_concurrency_limit_is_respected(service, adapter, settings):
    import asyncio

    active = 0
    peak = 0
    original = adapter.download

    async def slow_download(request, progress=None):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.2)
        active -= 1
        return await original(request, progress)

    adapter.download = slow_download  # type: ignore[method-assign]
    await settings.update(max_concurrent_downloads=1, duplicate_detection=False)
    for i in range(3):
        link = service.parser.parse(f"https://www.tiktok.com/@u/video/73000000000000000{i}0")
        job = await service.submit(link, chat_id=1)
        service.start(job.id)
    await service.wait_idle()
    assert peak == 1
