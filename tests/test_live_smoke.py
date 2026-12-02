"""OPTIONAL live smoke tests — real network, real platforms. Skipped unless you opt in.

Run locally with URLs of content you own or are authorised to download:

    REPOSTKIT_LIVE_TIKTOK_URL=https://www.tiktok.com/@you/video/...   \
    REPOSTKIT_LIVE_INSTAGRAM_URL=https://www.instagram.com/reel/...   \
    pytest -m live -v

Optionally set YTDLP_COOKIES_FILE for Instagram content that requires login.
A pass here only proves extraction works *today*; platforms change without notice.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.downloaders import DownloadRequest, LinkParser, default_adapters
from app.services.media import MediaTools
from tests.conftest import FFMPEG, FFPROBE

pytestmark = pytest.mark.live

CASES = [
    ("tiktok", os.environ.get("REPOSTKIT_LIVE_TIKTOK_URL")),
    ("instagram", os.environ.get("REPOSTKIT_LIVE_INSTAGRAM_URL")),
]


@pytest.mark.parametrize(("platform", "url"), CASES, ids=[c[0] for c in CASES])
async def test_live_download(platform: str, url: str | None, tmp_path: Path):
    if not url:
        pytest.skip(f"set REPOSTKIT_LIVE_{platform.upper()}_URL to run this live test")
    parser = LinkParser(default_adapters())
    link = await parser.resolve(parser.parse(url))
    assert link.platform == platform
    cookies = os.environ.get("YTDLP_COOKIES_FILE")
    result = await parser.adapter_for(platform).download(
        DownloadRequest(
            url=link.canonical_url,
            workdir=tmp_path,
            timeout=300,
            ffmpeg_path=FFMPEG,
            cookies_file=Path(cookies) if cookies else None,
        )
    )
    assert result.file_path.is_file() and result.file_path.stat().st_size > 0
    if FFMPEG and FFPROBE:
        info = await MediaTools(FFMPEG, FFPROBE).validate(result.file_path)
        assert info.video_codec
