"""Health checks and sanitised diagnostic export."""

from __future__ import annotations

import pytest

from app.database import JobStatus
from app.services.diagnostics import FAIL, INFO, OK, WARN, DiagnosticsService
from app.services.media import MediaTools
from app.utils.logsetup import LOG_FILE_NAME
from tests.conftest import FFMPEG, FFPROBE, create_item

TOKEN = "123456789:AAEhBP0av28mDdTEST-TOKEN-abcdefghijklmnop"


def make_diag(repos, storage, settings, tools=None, telegram_ok=True) -> DiagnosticsService:
    async def tg():
        return (True, "connected as @test_bot") if telegram_ok else (False, "unreachable")

    return DiagnosticsService(
        repos=repos,
        storage=storage,
        media_tools=tools or MediaTools(FFMPEG, FFPROBE),
        settings=settings,
        secrets=[TOKEN],
        config_summary={"TELEGRAM_BOT_TOKEN": "set", "TZ": "UTC"},
        telegram_check=tg,
    )


def by_name(report):
    return {c.name: c for c in report.checks}


async def test_platform_status_reflects_real_outcomes(repos, storage, settings):
    diag = make_diag(repos, storage, settings)
    checks = by_name(await diag.health())
    assert checks["TikTok extraction"].status == INFO
    assert "not yet verified" in checks["TikTok extraction"].detail

    job = await repos.jobs.create(
        "u", platform="tiktok", canonical_url="u", source_id="1", chat_id=1
    )
    item = await create_item(repos)
    await repos.jobs.update(job.id, status=JobStatus.DONE, media_id=item.id)
    checks = by_name(await diag.health())
    assert checks["TikTok extraction"].status == OK
    assert checks["TikTok extraction"].detail.startswith("verified")
    assert checks["Instagram extraction"].status == INFO  # nothing claimed without evidence

    job2 = await repos.jobs.create(
        "u2", platform="tiktok", canonical_url="u2", source_id="2", chat_id=1
    )
    await repos.jobs.update(
        job2.id,
        status=JobStatus.FAILED,
        error_code="EXTRACTION_FAILED",
        finished_at="2999-01-01T00:00:00+00:00",
    )
    checks = by_name(await diag.health())
    assert checks["TikTok extraction"].status == WARN
    assert "last attempt failed" in checks["TikTok extraction"].detail
    assert checks["Jobs"].status == WARN
    assert checks["Instagram publishing"].detail.startswith("not configured")


async def test_missing_ffmpeg_and_telegram_reported(repos, storage, settings):
    diag = make_diag(repos, storage, settings, tools=MediaTools(None, None), telegram_ok=False)
    report = await diag.health()
    checks = by_name(report)
    assert checks["FFmpeg"].status == WARN and "not installed" in checks["FFmpeg"].detail
    assert checks["FFprobe"].status == FAIL
    assert checks["Telegram"].status == FAIL
    assert checks["Database"].status == OK
    assert report.overall == FAIL


@pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="FFmpeg not available")
async def test_ffmpeg_installed_and_runs(repos, storage, settings):
    checks = by_name(await make_diag(repos, storage, settings).health())
    assert checks["FFmpeg"].status == OK and "runs" in checks["FFmpeg"].detail


@pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="FFmpeg not available")
async def test_discovered_ffmpeg_reported_with_source(repos, storage, settings, monkeypatch):
    """FFmpeg found only in the project .tools folder (not PATH) shows as available."""
    from pathlib import Path

    from app.services import media as media_mod

    monkeypatch.setattr(media_mod.shutil, "which", lambda *_a, **_k: None)
    tools = MediaTools.discover(None, None, search_dirs=(Path(FFMPEG).parent,))
    checks = by_name(await make_diag(repos, storage, settings, tools=tools).health())
    for name in ("FFmpeg", "FFprobe"):
        assert checks[name].status == OK
        assert checks[name].detail.endswith(f"({media_mod.SOURCE_BUNDLED}, runs)")


async def test_broken_binary_is_not_reported_as_available(repos, storage, settings, tmp_path):
    fake = tmp_path / "ffmpeg.exe"
    fake.write_bytes(b"not a program")
    tools = MediaTools(str(fake), str(fake))
    checks = by_name(await make_diag(repos, storage, settings, tools=tools).health())
    assert checks["FFmpeg"].status == FAIL and "failed to run" in checks["FFmpeg"].detail
    assert checks["FFprobe"].status == FAIL


async def test_report_is_complete_and_sanitised(repos, storage, settings):
    job = await repos.jobs.create(
        "https://www.tiktok.com/@a/video/1",
        platform="tiktok",
        canonical_url="x",
        source_id="1",
        chat_id=1,
    )
    await repos.jobs.update(
        job.id,
        status=JobStatus.FAILED,
        error_code="EXTRACTION_FAILED",
        error_message="Media extraction failed.",
        error_detail=f"Traceback ...\nPOST https://api.telegram.org/bot{TOKEN}/x\n"
        "Cookie: sessionid=COOKIESECRET\nAuthorization: Bearer HEADERSECRET",
    )
    (storage.logs / LOG_FILE_NAME).write_text(
        f"2026-12-01 INFO started with token {TOKEN}\npassword=hunter2hunter2\n"
        f"file at {storage.root / 'media' / 'originals' / 'x.mp4'}\n",
        encoding="utf-8",
    )
    report = await make_diag(repos, storage, settings).build_report()
    for needle in (
        "RepostKit diagnostic report",
        "Python:",
        "yt-dlp:",
        "aiogram:",
        "== Health ==",
        "== Settings ==",
        "Job #",
        "EXTRACTION_FAILED",
        "Traceback",
        "== Log tail",
    ):
        assert needle in report
    for secret in (TOKEN, "AAEhBP0av28mDd", "COOKIESECRET", "HEADERSECRET", "hunter2hunter2"):
        assert secret not in report
    assert str(storage.root) not in report
    assert "<DATA_DIR>" in report
