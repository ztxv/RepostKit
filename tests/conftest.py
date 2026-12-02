from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from app.database import Database, Repositories
from app.services.captions import CaptionService
from app.services.media import MediaTools
from app.services.settings import AppSettings, SettingsService
from app.services.storage import Storage

ROOT = Path(__file__).resolve().parents[1]


def find_ffmpeg() -> tuple[str | None, str | None]:
    """FFmpeg for integration tests: REPOSTKIT_TEST_FFMPEG_DIR, the local .tools copy, or PATH."""
    candidates = []
    if os.environ.get("REPOSTKIT_TEST_FFMPEG_DIR"):
        candidates.append(Path(os.environ["REPOSTKIT_TEST_FFMPEG_DIR"]))
    candidates.append(ROOT / ".tools" / "ffmpeg" / "bin")
    for d in candidates:
        for suffix in ("", ".exe"):
            ff, fp = d / f"ffmpeg{suffix}", d / f"ffprobe{suffix}"
            if ff.is_file() and fp.is_file():
                return str(ff), str(fp)
    return shutil.which("ffmpeg"), shutil.which("ffprobe")


FFMPEG, FFPROBE = find_ffmpeg()
requires_ffmpeg = pytest.mark.skipif(
    not (FFMPEG and FFPROBE), reason="FFmpeg/FFprobe not available"
)


@pytest.fixture
async def db(tmp_path: Path):
    database = await Database.open(tmp_path / "test.db")
    yield database
    await database.close()


@pytest.fixture
def repos(db: Database) -> Repositories:
    return Repositories(db)


@pytest.fixture
async def settings(repos: Repositories) -> SettingsService:
    svc = SettingsService(repos.settings, AppSettings())
    await svc.load()
    return svc


@pytest.fixture
def storage(tmp_path: Path) -> Storage:
    s = Storage(tmp_path / "data")
    s.ensure_dirs()
    return s


@pytest.fixture
def captions(repos: Repositories, settings: SettingsService) -> CaptionService:
    return CaptionService(repos.presets, repos.hashtags, repos.media, settings)


@pytest.fixture
def media_tools() -> MediaTools:
    if not (FFMPEG and FFPROBE):
        pytest.skip("FFmpeg/FFprobe not available")
    return MediaTools(FFMPEG, FFPROBE, timeout=120)


def make_video(
    path: Path,
    seconds: float = 2,
    size: str = "320x568",
    vcodec: str = "libx264",
    acodec: str | None = "aac",
    extra: list[str] | None = None,
) -> Path:
    """Synthesise a small test video with FFmpeg (no external media needed)."""
    assert FFMPEG, "FFmpeg required"
    args = [
        FFMPEG,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"testsrc=size={size}:rate=25:duration={seconds}",
    ]
    if acodec:
        args += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}"]
    args += ["-c:v", vcodec, "-pix_fmt", "yuv420p"]
    if acodec:
        args += ["-c:a", acodec, "-shortest"]
    args += extra or []
    args.append(str(path))
    subprocess.run(args, check=True, timeout=120)
    return path


async def create_item(repos: Repositories, **overrides) -> object:
    values = {
        "platform": "tiktok",
        "source_id": overrides.pop("source_id", "7000000000000000001"),
        "original_url": "https://www.tiktok.com/@creator/video/7000000000000000001",
        "canonical_url": "https://www.tiktok.com/@creator/video/7000000000000000001",
        "creator": "creator",
        "original_caption": "original text",
        "caption": "Credit: @creator",
        "duration": 12.0,
        "width": 1080,
        "height": 1920,
        "file_size": 1000,
    }
    values.update(overrides)
    return await repos.media.create(**values)
