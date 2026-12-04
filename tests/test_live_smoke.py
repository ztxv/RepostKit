"""OPTIONAL live smoke tests — real network, real platforms. Skipped unless you opt in.

Run locally with URLs of content you own or are authorised to download:

    REPOSTKIT_LIVE_TIKTOK_URL=https://www.tiktok.com/@you/video/...   \
    REPOSTKIT_LIVE_INSTAGRAM_URL=https://www.instagram.com/reel/...   \
    REPOSTKIT_LIVE_REDDIT_URL=https://www.reddit.com/r/.../comments/... \
    REPOSTKIT_LIVE_THREADS_URL=https://www.threads.com/@.../post/...  \
    pytest -m live -v

Optionally set YTDLP_COOKIES_FILE for Instagram content that requires login.
A pass here only proves extraction works *today*; platforms change without notice.
Reddit downloading is disabled in the app since V2.3; its live test exercises the dormant
extractor, e.g. before re-enabling it.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.downloaders import DownloadRequest, LinkParser, RedditAdapter, default_adapters
from app.services.media import MediaTools
from tests.conftest import FFMPEG, FFPROBE

pytestmark = pytest.mark.live

CASES = [
    ("tiktok", os.environ.get("REPOSTKIT_LIVE_TIKTOK_URL")),
    ("instagram", os.environ.get("REPOSTKIT_LIVE_INSTAGRAM_URL")),
    ("x", os.environ.get("REPOSTKIT_LIVE_X_URL")),
    ("reddit", os.environ.get("REPOSTKIT_LIVE_REDDIT_URL")),
]


@pytest.mark.parametrize(("platform", "url"), CASES, ids=[c[0] for c in CASES])
async def test_live_download(platform: str, url: str | None, tmp_path: Path):
    if not url:
        pytest.skip(f"set REPOSTKIT_LIVE_{platform.upper()}_URL to run this live test")
    # Reddit downloading is disabled in the app (V2.3); this checks the dormant extractor.
    adapters = [
        RedditAdapter(enabled=True) if a.platform == "reddit" else a for a in default_adapters()
    ]
    parser = LinkParser(adapters)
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
        if platform == "reddit" and result.extra.get("has_audio"):
            # Reddit serves audio separately: it must have been merged in.
            assert info.audio_codec, "Reddit audio was available but is missing"


async def test_live_threads_status():
    """Reports what the installed yt-dlp can do with a real Threads link (read-only)."""
    url = os.environ.get("REPOSTKIT_LIVE_THREADS_URL")
    if not url:
        pytest.skip("set REPOSTKIT_LIVE_THREADS_URL to run this live test")
    parser = LinkParser(default_adapters())
    link = await parser.resolve(parser.parse(url))
    assert link.platform == "threads"
    reason = parser.adapter_for("threads").unavailable_reason()
    if reason:
        pytest.skip(f"Threads collection is not available with this yt-dlp: {reason}")


async def test_live_instagram_connection_read_only():
    """Checks the configured token against Meta. Never creates a container or a post."""
    if os.environ.get("REPOSTKIT_LIVE_INSTAGRAM_CHECK") != "1":
        pytest.skip("set REPOSTKIT_LIVE_INSTAGRAM_CHECK=1 (and Instagram .env values) to run")
    from app.config import load_config
    from app.main import make_instagram_client

    client = make_instagram_client(load_config())
    if client is None:
        pytest.skip("INSTAGRAM_ACCESS_TOKEN / INSTAGRAM_USER_ID are not configured")
    account = await client.account()
    assert account.id
    print(f"Token is valid for @{account.username} ({client.login_type} login)")
