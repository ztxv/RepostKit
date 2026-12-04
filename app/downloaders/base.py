"""Common downloader interface shared by all platform adapters.

To add a platform (e.g. YouTube Shorts) later: subclass ``PlatformAdapter`` (or
``YtDlpAdapter`` when yt-dlp supports it), implement ``hosts`` / ``parse`` and register
it in ``app.downloaders.default_registry``. Nothing else in the application changes.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any


class ErrorCode(StrEnum):
    UNSUPPORTED = "UNSUPPORTED"
    UNSAFE_URL = "UNSAFE_URL"
    NETWORK = "NETWORK"
    TIMEOUT = "TIMEOUT"
    RATE_LIMITED = "RATE_LIMITED"
    LOGIN_REQUIRED = "LOGIN_REQUIRED"
    PRIVATE = "PRIVATE"
    NOT_FOUND = "NOT_FOUND"
    TOO_LARGE = "TOO_LARGE"
    NO_VIDEO = "NO_VIDEO"
    EXTRACTION_FAILED = "EXTRACTION_FAILED"
    INVALID_MEDIA = "INVALID_MEDIA"
    STORAGE = "STORAGE"
    INTERNAL = "INTERNAL"


TRANSIENT_CODES = frozenset({ErrorCode.NETWORK, ErrorCode.TIMEOUT, ErrorCode.RATE_LIMITED})

ERROR_MESSAGES: dict[ErrorCode, str] = {
    ErrorCode.UNSUPPORTED: (
        "This link isn't a supported TikTok, Instagram, X (Twitter) or Reddit video."
    ),
    ErrorCode.UNSAFE_URL: "This link was blocked by RepostKit's URL safety checks.",
    ErrorCode.NETWORK: "Network problem while contacting the platform.",
    ErrorCode.TIMEOUT: "The download took too long and was stopped.",
    ErrorCode.RATE_LIMITED: "The platform is rate-limiting requests. Try again later.",
    ErrorCode.LOGIN_REQUIRED: "The platform requires a login to view this video.",
    ErrorCode.PRIVATE: "This video is private or restricted.",
    ErrorCode.NOT_FOUND: "The video was not found — it may have been deleted.",
    ErrorCode.TOO_LARGE: "The video is larger than the configured maximum file size.",
    ErrorCode.NO_VIDEO: "This post doesn't contain a video.",
    ErrorCode.EXTRACTION_FAILED: "Media extraction failed.",
    ErrorCode.INVALID_MEDIA: "The downloaded file is not a valid video.",
    ErrorCode.STORAGE: "Couldn't store the file (disk full or not writable?).",
    ErrorCode.INTERNAL: "Unexpected internal error.",
}


class UnsupportedUrl(Exception):
    """The text is not a supported (or recognisable) platform video URL."""


class UnsafeUrl(Exception):
    """The URL failed safety validation (scheme, host, credentials, redirect target...)."""


class DownloadError(Exception):
    def __init__(self, code: ErrorCode, detail: str = "", message: str | None = None) -> None:
        self.code = ErrorCode(code)
        self.message = message or ERROR_MESSAGES[self.code]
        self.detail = detail
        super().__init__(f"{self.code}: {self.message}")

    @property
    def transient(self) -> bool:
        return self.code in TRANSIENT_CODES


@dataclass(frozen=True)
class ParsedLink:
    platform: str
    original_url: str
    canonical_url: str
    source_id: str | None
    kind: str  # "video", "reel", "post", or "short" (needs redirect resolution)

    @property
    def needs_resolution(self) -> bool:
        return self.kind == "short"


@dataclass
class DownloadRequest:
    url: str
    workdir: Path
    quality: str = "original"  # original | 1080 | 720
    max_bytes: int = 500 * 1024 * 1024
    timeout: float = 300
    ffmpeg_path: str | None = None
    cookies_file: Path | None = None


@dataclass
class DownloadResult:
    file_path: Path
    source_id: str | None = None
    creator: str | None = None
    caption: str | None = None
    duration: float | None = None
    width: int | None = None
    height: int | None = None
    webpage_url: str | None = None
    community: str | None = None  # e.g. "r/videos" for Reddit
    extra: dict[str, Any] = field(default_factory=dict)


ProgressCallback = Callable[[int, int | None], Awaitable[None]]


class PlatformAdapter(ABC):
    platform: str
    display_name: str
    emoji: str
    hosts: frozenset[str]
    short_hosts: frozenset[str] = frozenset()
    # True for general-purpose shorteners (t.co) that may lead to another supported platform.
    generic_shortener: bool = False

    def unavailable_reason(self) -> str | None:
        """Why links of this platform can't be collected right now (None = they can).

        Lets RepostKit recognise a platform's links — and say so honestly — before a
        working extractor exists (see the Threads adapter).
        """
        return None

    @abstractmethod
    def parse(self, host: str, path: str, original_url: str) -> ParsedLink:
        """Parse a URL on one of ``hosts``. Raise UnsupportedUrl for non-video pages."""

    @abstractmethod
    async def download(
        self, request: DownloadRequest, progress: ProgressCallback | None = None
    ) -> DownloadResult:
        """Acquire the media into ``request.workdir``. Raise DownloadError on failure."""
