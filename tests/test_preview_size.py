"""V2.3: compatibility previews are sized from the source, not from a fixed bitrate.

A 285 KB HEVC TikTok clip produced a 1.3 MB H.264 preview because the encoder always
targeted the 720p cap (2500 kbps). Previews are still made whenever the original isn't
H.264/AAC (playback compatibility is unchanged), but their bitrate is now limited to about
twice the source's.
"""

from __future__ import annotations

import subprocess

import pytest

from app.services.media import (
    MIN_COMPAT_VIDEO_KBPS,
    PREVIEW_CAPS_KBPS,
    MediaTools,
    ProbeInfo,
    preview_video_cap,
)
from tests.conftest import FFMPEG, make_video, requires_ffmpeg


def probe(size: int, duration: float | None) -> ProbeInfo:
    return ProbeInfo(duration, 1080, 1920, "hevc", "aac", "mov,mp4", size)


def test_low_bitrate_sources_get_a_proportionate_preview_bitrate() -> None:
    # The reported clip: 291,509 bytes over 8.78 s is ~266 kbps in total.
    assert preview_video_cap(2500, probe(291_509, 8.775692)) == MIN_COMPAT_VIDEO_KBPS
    # 1 MB over 8 s (~1000 kbps) -> twice that, still under the 720p cap.
    assert preview_video_cap(2500, probe(1_000_000, 8.0)) == 2000


def test_high_bitrate_sources_keep_the_existing_quality_cap() -> None:
    # e.g. a 3.7 MB, 19.8 s VP9 Instagram reel (~1.5 Mbps): unchanged at 2500 kbps.
    assert preview_video_cap(2500, probe(3_743_892, 19.8)) == PREVIEW_CAPS_KBPS["720"]
    assert preview_video_cap(1200, probe(43_567_170, 108.7)) == PREVIEW_CAPS_KBPS["480"]


def test_unknown_duration_or_size_falls_back_to_the_quality_cap() -> None:
    assert preview_video_cap(2500, probe(500_000, None)) == 2500
    assert preview_video_cap(2500, probe(500_000, 0)) == 2500
    assert preview_video_cap(2500, probe(0, 5.0)) == 2500


def _has_encoder(name: str) -> bool:
    if not FFMPEG:
        return False
    out = subprocess.run(
        [FFMPEG, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=30
    ).stdout
    return f" {name} " in out


@requires_ffmpeg
async def test_low_bitrate_hevc_preview_stays_compatible_and_proportionate(
    media_tools: MediaTools, tmp_path
) -> None:
    if not _has_encoder("libx265"):
        pytest.skip("FFmpeg build has no libx265")
    src = make_video(
        tmp_path / "clip.mp4",
        seconds=6,
        size="540x960",
        vcodec="libx265",
        extra=["-b:v", "150k", "-tag:v", "hvc1", "-x265-params", "log-level=error"],
    )
    info = await media_tools.validate(src)
    assert info.video_codec == "hevc"
    assert not media_tools.is_telegram_playable(info, src)  # still needs a preview
    dst = tmp_path / "clip.preview.mp4"
    size = await media_tools.make_preview(src, dst, info, max_bytes=50 * 1024 * 1024)
    preview = await media_tools.validate(dst)
    assert preview.video_codec == "h264" and preview.audio_codec == "aac"
    assert media_tools.is_telegram_playable(preview, dst)
    # Bounded by the proportionate budget (video ceiling + 96 kbps audio, plus container
    # overhead), not by the 2500 kbps cap that used to apply.
    budget_bytes = (MIN_COMPAT_VIDEO_KBPS + 96) * 1000 / 8 * info.duration
    assert size <= budget_bytes * 1.25
    assert size < 2500 * 1000 / 8 * info.duration * 0.5
