"""Platform adapters. Add new platforms by appending an adapter to ``default_adapters``."""

from app.downloaders.base import (
    DownloadError,
    DownloadRequest,
    DownloadResult,
    ErrorCode,
    ParsedLink,
    PlatformAdapter,
    UnsafeUrl,
    UnsupportedUrl,
)
from app.downloaders.instagram import InstagramAdapter
from app.downloaders.reddit import RedditAdapter
from app.downloaders.threads import ThreadsAdapter
from app.downloaders.tiktok import TikTokAdapter
from app.downloaders.urls import LinkParser
from app.downloaders.x import XAdapter


def default_adapters() -> list[PlatformAdapter]:
    return [TikTokAdapter(), InstagramAdapter(), XAdapter(), RedditAdapter(), ThreadsAdapter()]


PLATFORM_NAMES = {
    "tiktok": "TikTok",
    "instagram": "Instagram",
    "x": "X (Twitter)",
    "reddit": "Reddit",
    "threads": "Threads",
}
PLATFORM_EMOJI = {"tiktok": "🎵", "instagram": "📸", "x": "𝕏", "reddit": "👽", "threads": "🧵"}
# How each platform writes a user handle (Reddit says u/name; the others @name).
HANDLE_PREFIX = {"reddit": "u/"}


def platform_name(platform: str | None) -> str:
    return PLATFORM_NAMES.get(platform or "", (platform or "Unknown").title())


def creator_handle(platform: str | None, creator: str | None) -> str | None:
    """``@name`` (or ``u/name`` on Reddit) for display and captions; None if unknown."""
    if not creator:
        return None
    return f"{HANDLE_PREFIX.get(platform or '', '@')}{creator}"


__all__ = [
    "PLATFORM_EMOJI",
    "PLATFORM_NAMES",
    "DownloadError",
    "DownloadRequest",
    "DownloadResult",
    "ErrorCode",
    "InstagramAdapter",
    "LinkParser",
    "ParsedLink",
    "PlatformAdapter",
    "RedditAdapter",
    "ThreadsAdapter",
    "TikTokAdapter",
    "UnsafeUrl",
    "UnsupportedUrl",
    "XAdapter",
    "creator_handle",
    "default_adapters",
    "platform_name",
]
