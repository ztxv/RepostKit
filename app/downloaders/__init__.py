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
from app.downloaders.tiktok import TikTokAdapter
from app.downloaders.urls import LinkParser
from app.downloaders.x import XAdapter


def default_adapters() -> list[PlatformAdapter]:
    return [TikTokAdapter(), InstagramAdapter(), XAdapter()]


PLATFORM_NAMES = {"tiktok": "TikTok", "instagram": "Instagram", "x": "X (Twitter)"}
PLATFORM_EMOJI = {"tiktok": "🎵", "instagram": "📸", "x": "𝕏"}


def platform_name(platform: str | None) -> str:
    return PLATFORM_NAMES.get(platform or "", (platform or "Unknown").title())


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
    "TikTokAdapter",
    "UnsafeUrl",
    "UnsupportedUrl",
    "XAdapter",
    "default_adapters",
    "platform_name",
]
