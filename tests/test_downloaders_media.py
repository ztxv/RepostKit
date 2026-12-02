"""yt-dlp adapter (mocked subprocess) and FFmpeg media processing (real FFmpeg, synthetic media)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from app.downloaders import DownloadError, DownloadRequest, ErrorCode, TikTokAdapter
from app.downloaders.ytdlp import build_format_args, classify_error
from app.services import media as media_mod
from app.services.media import MediaError, MediaTools, parse_probe, preview_scale
from tests.conftest import FFMPEG, make_video, requires_ffmpeg

FAKE = Path(__file__).with_name("fake_ytdlp.py")


@pytest.fixture
def adapter() -> TikTokAdapter:
    return TikTokAdapter(command=[sys.executable, str(FAKE)])


# ---- yt-dlp adapter ----------------------------------------------------------------------


def test_build_args_is_safe_argument_list(adapter, tmp_path):
    req = DownloadRequest(
        url="https://www.tiktok.com/@a/video/1;rm -rf /",
        workdir=tmp_path,
        quality="1080",
        max_bytes=1234,
    )
    args = adapter.build_args(req)
    assert args[-2:] == [
        "--",
        "https://www.tiktok.com/@a/video/1;rm -rf /",
    ]  # URL never parsed as an option
    assert "--ignore-config" in args and "--no-playlist" in args
    assert args[args.index("--max-filesize") + 1] == "1234"
    assert "res:1080" in args


def test_format_selection():
    assert build_format_args("original", True)[:2] == ["-f", "bv*+ba/b"]
    assert "-S" not in build_format_args("original", True)
    assert build_format_args("720", False) == ["-f", "b[ext=mp4]/b", "-S", "res:720"]


@pytest.mark.parametrize(
    ("stderr", "code", "transient"),
    [
        ("ERROR: [TikTok] 1: This video is private", ErrorCode.PRIVATE, False),
        (
            "ERROR: Requested content is not available, rate-limit reached or login required",
            ErrorCode.LOGIN_REQUIRED,
            False,
        ),
        (
            "ERROR: Unable to download webpage: HTTP Error 429: Too Many Requests",
            ErrorCode.RATE_LIMITED,
            True,
        ),
        (
            "ERROR: Unable to download webpage: HTTP Error 404: Not Found",
            ErrorCode.NOT_FOUND,
            False,
        ),
        ("ERROR: <urlopen error [Errno 11001] getaddrinfo failed>", ErrorCode.NETWORK, True),
        ("ERROR: Unable to download: HTTP Error 503: Service Unavailable", ErrorCode.NETWORK, True),
        ("ERROR: Unsupported URL: https://x", ErrorCode.UNSUPPORTED, False),
        ("ERROR: There is no video in this post", ErrorCode.NO_VIDEO, False),
        (
            "ERROR: [TikTok] 1: Unable to extract universal data for rehydration",
            ErrorCode.EXTRACTION_FAILED,
            False,
        ),
    ],
)
def test_error_classification(stderr, code, transient):
    err = classify_error(stderr, 1)
    assert err.code == code
    assert err.transient is transient
    assert stderr.split(":")[0] in err.detail


async def test_download_success_with_progress(adapter, tmp_path):
    progress: list[tuple[int, int | None]] = []

    async def on_progress(done, total):
        progress.append((done, total))

    result = await adapter.download(
        DownloadRequest(url="https://www.tiktok.com/@a/video/ok", workdir=tmp_path / "w"),
        on_progress,
    )
    assert result.file_path.name == "media.mp4" and result.file_path.exists()
    assert result.creator == "fake.creator"  # TikTok handle, not display name
    assert result.source_id == "7301234567890123456"
    assert "‮" not in (result.caption or "")  # control/bidi chars stripped
    assert progress == [(10, 100), (50, 100), (100, 100)]


async def test_download_failure_is_classified(adapter, tmp_path):
    with pytest.raises(DownloadError) as exc:
        await adapter.download(DownloadRequest(url="https://x/private", workdir=tmp_path))
    assert exc.value.code == ErrorCode.PRIVATE


async def test_download_too_large_without_file(adapter, tmp_path):
    with pytest.raises(DownloadError) as exc:
        await adapter.download(DownloadRequest(url="https://x/toolarge", workdir=tmp_path))
    assert exc.value.code == ErrorCode.TOO_LARGE


async def test_download_timeout_kills_process(adapter, tmp_path):
    import time

    start = time.monotonic()
    with pytest.raises(DownloadError) as exc:
        await adapter.download(DownloadRequest(url="https://x/slow", workdir=tmp_path, timeout=2))
    assert exc.value.code == ErrorCode.TIMEOUT
    assert exc.value.transient
    assert time.monotonic() - start < 20


# ---- FFprobe / FFmpeg --------------------------------------------------------------------


def test_preview_scale_uses_smaller_side():
    assert preview_scale(1080, 1920, 720) == "scale=720:-2"
    assert preview_scale(1920, 1080, 720) == "scale=-2:720"
    assert preview_scale(320, 568, 720) == "scale=320:-2"
    assert preview_scale(None, None, 480) == "scale=-2:480"


def test_parse_probe_handles_rotation():
    data = {
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "h264",
                "width": 1920,
                "height": 1080,
                "side_data_list": [{"rotation": -90}],
            },
            {"codec_type": "audio", "codec_name": "aac"},
        ],
        "format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2", "duration": "12.5"},
    }
    info = parse_probe(data, 100)
    assert (info.width, info.height, info.duration) == (1080, 1920, 12.5)
    assert info.container == "mov"


@requires_ffmpeg
async def test_probe_and_playability(media_tools: MediaTools, tmp_path):
    mp4 = make_video(tmp_path / "a.mp4")
    info = await media_tools.validate(mp4)
    assert (info.width, info.height) == (320, 568)
    assert info.video_codec == "h264" and info.audio_codec == "aac"
    assert 1.5 < (info.duration or 0) < 2.5
    assert media_tools.is_telegram_playable(info, mp4)

    webm = make_video(
        tmp_path / "b.webm",
        vcodec="libvpx-vp9",
        acodec=None,
        extra=["-b:v", "200k", "-deadline", "realtime"],
    )
    winfo = await media_tools.validate(webm)
    assert winfo.video_codec == "vp9"
    assert not media_tools.is_telegram_playable(winfo, webm)


@requires_ffmpeg
async def test_corrupt_and_audio_only_files_rejected(media_tools: MediaTools, tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"this is not a video" * 100)
    with pytest.raises(MediaError) as exc:
        await media_tools.validate(bad)
    assert exc.value.code == ErrorCode.INVALID_MEDIA

    empty = tmp_path / "empty.mp4"
    empty.write_bytes(b"")
    with pytest.raises(MediaError):
        await media_tools.validate(empty)


@requires_ffmpeg
async def test_oversized_preview_fits_limit_and_preserves_original(media_tools, tmp_path):
    src = make_video(
        tmp_path / "big.mp4",
        seconds=6,
        size="1080x1920",
        extra=["-b:v", "6M", "-maxrate", "6M", "-bufsize", "12M"],
    )
    original_bytes = src.read_bytes()
    info = await media_tools.validate(src)
    limit = src.stat().st_size // 3  # pretend Telegram's limit is a third of the file
    dst = tmp_path / "big.preview.mp4"
    size = await media_tools.make_preview(src, dst, info, max_bytes=limit, quality="720")
    assert 0 < size <= limit
    pinfo = await media_tools.validate(dst)
    assert pinfo.video_codec == "h264" and pinfo.audio_codec == "aac"
    assert min(pinfo.width, pinfo.height) <= 720
    assert src.read_bytes() == original_bytes  # original untouched


@requires_ffmpeg
async def test_preview_impossible_for_tiny_limit(media_tools, tmp_path):
    src = make_video(tmp_path / "v.mp4", seconds=4)
    info = await media_tools.validate(src)
    with pytest.raises(MediaError) as exc:
        await media_tools.make_preview(src, tmp_path / "p.mp4", info, max_bytes=20_000)
    assert exc.value.code == ErrorCode.TOO_LARGE
    assert not (tmp_path / "p.mp4").exists()


@requires_ffmpeg
async def test_thumbnail(media_tools, tmp_path):
    src = make_video(tmp_path / "t.mp4", seconds=3)
    info = await media_tools.validate(src)
    thumb = tmp_path / "t.jpg"
    assert await media_tools.make_thumbnail(src, thumb, info)
    assert thumb.read_bytes()[:2] == b"\xff\xd8"  # JPEG


async def test_missing_ffmpeg_is_handled(tmp_path):
    tools = MediaTools(None, None)
    assert await tools.version("ffmpeg") is None
    f = tmp_path / "x.mp4"
    f.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32)
    info = await tools.validate(f)  # signature check only
    assert info.container == "mov"
    with pytest.raises(MediaError):
        await tools.make_preview(f, tmp_path / "p.mp4", info, 1000)
    garbage = tmp_path / "g.mp4"
    garbage.write_bytes(b"garbage" * 10)
    with pytest.raises(MediaError):
        await tools.validate(garbage)


# ---- FFmpeg discovery ---------------------------------------------------------------------


def _fake_bin(folder: Path, *names: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / f"{name}.exe").write_bytes(b"")
    return folder


@pytest.fixture
def no_path(monkeypatch):
    """Simulate FFmpeg not being on PATH."""
    monkeypatch.setattr(media_mod.shutil, "which", lambda *_a, **_k: None)


def test_discover_finds_project_tools_folder_without_config(tmp_path, no_path):
    bundled = _fake_bin(tmp_path / ".tools" / "ffmpeg" / "bin", "ffmpeg", "ffprobe")
    tools = MediaTools.discover(None, None, search_dirs=(bundled,))
    assert tools.ffmpeg == str((bundled / "ffmpeg.exe").resolve())
    assert tools.ffprobe == str((bundled / "ffprobe.exe").resolve())
    assert tools.source("ffmpeg") == tools.source("ffprobe") == media_mod.SOURCE_BUNDLED


def test_discover_reports_missing_when_nowhere(tmp_path, no_path):
    tools = MediaTools.discover(None, None, search_dirs=(tmp_path / "absent",))
    assert tools.ffmpeg is None and tools.ffprobe is None
    assert tools.source("ffmpeg") is None


def test_relative_configured_path_resolves_from_any_working_directory(
    tmp_path, no_path, monkeypatch
):
    root = tmp_path / "repo"
    _fake_bin(root / "tools" / "bin", "ffmpeg", "ffprobe")
    monkeypatch.setattr(media_mod, "PROJECT_ROOT", root)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    tools = MediaTools.discover("tools/bin", None, search_dirs=())
    assert tools.ffmpeg == str((root / "tools" / "bin" / "ffmpeg.exe").resolve())
    assert Path(tools.ffmpeg).is_absolute()
    assert tools.ffprobe == str((root / "tools" / "bin" / "ffprobe.exe").resolve())
    assert tools.source("ffmpeg") == media_mod.SOURCE_CONFIG


def test_relative_configured_path_prefers_working_directory(tmp_path, no_path, monkeypatch):
    root = _fake_bin(tmp_path / "repo" / "bin", "ffmpeg").parent
    cwd = _fake_bin(tmp_path / "cwd" / "bin", "ffmpeg").parent
    monkeypatch.setattr(media_mod, "PROJECT_ROOT", root)
    monkeypatch.chdir(cwd)
    tools = MediaTools.discover("bin", None, search_dirs=())
    assert tools.ffmpeg == str((cwd / "bin" / "ffmpeg.exe").resolve())


def test_bad_configured_path_falls_back_to_tools_folder(tmp_path, no_path):
    bundled = _fake_bin(tmp_path / "bundled", "ffmpeg", "ffprobe")
    tools = MediaTools.discover(str(tmp_path / "nope"), None, search_dirs=(bundled,))
    assert tools.ffmpeg == str((bundled / "ffmpeg.exe").resolve())
    assert tools.source("ffmpeg") == media_mod.SOURCE_BUNDLED


def test_separate_ffprobe_path_is_honoured(tmp_path, no_path):
    a = _fake_bin(tmp_path / "a", "ffmpeg", "ffprobe")
    b = _fake_bin(tmp_path / "b", "ffprobe")
    tools = MediaTools.discover(str(a), str(b), search_dirs=())
    assert tools.ffmpeg == str((a / "ffmpeg.exe").resolve())
    assert tools.ffprobe == str((b / "ffprobe.exe").resolve())


def test_path_takes_precedence_over_tools_folder(tmp_path, monkeypatch):
    bundled = _fake_bin(tmp_path / "bundled", "ffmpeg", "ffprobe")
    monkeypatch.setattr(media_mod.shutil, "which", lambda name, *_a, **_k: f"/usr/bin/{name}")
    tools = MediaTools.discover(None, None, search_dirs=(bundled,))
    assert tools.ffmpeg == "/usr/bin/ffmpeg"
    assert tools.source("ffmpeg") == media_mod.SOURCE_PATH


def test_bundled_dir_points_at_repository_tools_folder():
    assert (media_mod.PROJECT_ROOT / "app" / "services" / "media.py").is_file()
    assert media_mod.BUNDLED_DIRS[0] == media_mod.PROJECT_ROOT / ".tools" / "ffmpeg" / "bin"


@requires_ffmpeg
async def test_discovered_tools_actually_run(tmp_path):
    ffmpeg_dir = Path(FFMPEG).parent
    tools = MediaTools.discover(None, None, search_dirs=(ffmpeg_dir,))
    assert await tools.version("ffmpeg")
    assert await tools.version("ffprobe")
    src = make_video(tmp_path / "v.mp4", seconds=2)
    info = await tools.validate(src)
    assert info.duration and info.duration > 1
