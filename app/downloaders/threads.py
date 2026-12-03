"""Meta Threads adapter: link recognition now, video collection when a legitimate extractor
exists.

Status (verified December 2026, see docs/PLATFORMS.md):

* yt-dlp (2026.11.23, the version RepostKit pins) has **no Threads extractor**.
* Logged-out requests to a Threads post page are answered with a login/consent page that
  contains no post data and no video URL, so there is nothing a lightweight, honest
  adapter could read without signing in or impersonating another client.
* Meta's official Threads API only exposes media of the *authenticated account's own*
  posts, so it cannot collect videos shared by others.

RepostKit therefore recognises Threads links (so they are never mistaken for Instagram or
reported as "unknown"), normalises them, and explains why they can't be collected yet. If a
future yt-dlp release adds a Threads extractor, ``pip install -U yt-dlp`` enables
collection automatically: downloads then go through yt-dlp restricted to that extractor,
with the same safety and processing pipeline as every other platform.

Recognised forms (threads.com, threads.net, with or without www.)::

    /@<user>/post/<code>[/media|/embed]   (tracking parameters such as ?xmt= are dropped)
    /t/<code>                              (short share link, resolved safely)
"""

from __future__ import annotations

import functools
import logging
import re

from app.downloaders.base import (
    DownloadError,
    DownloadRequest,
    DownloadResult,
    ErrorCode,
    ParsedLink,
    ProgressCallback,
    UnsupportedUrl,
)
from app.downloaders.ytdlp import YtDlpAdapter

log = logging.getLogger(__name__)

_USER = r"(?P<user>[A-Za-z0-9._]{1,30})"
_CODE = r"(?P<code>[A-Za-z0-9_-]{6,64})"
_POST_RE = re.compile(rf"^/@{_USER}/post/{_CODE}(?:/(?:media|embed))?/?$")
_SHORT_RE = re.compile(rf"^/t/{_CODE}/?$")

MSG_UNAVAILABLE = (
    "Threads videos can't be collected yet: Threads only shows posts to signed-in "
    "visitors, and yt-dlp has no Threads support. RepostKit will collect Threads links "
    "automatically once yt-dlp adds it (update with: pip install -U yt-dlp)."
)


def post_url(user: str, code: str) -> str:
    return f"https://www.threads.com/@{user}/post/{code}"


@functools.cache
def ytdlp_threads_extractors() -> tuple[str, ...]:
    """Names of yt-dlp extractors for Threads in the installed version (cached)."""
    try:
        from yt_dlp.extractor import gen_extractor_classes
    except ImportError:  # pragma: no cover - yt-dlp is a hard dependency
        return ()
    names = []
    for ie in gen_extractor_classes():
        name = str(getattr(ie, "IE_NAME", "") or "")
        if name.lower().startswith("threads"):
            names.append(name.lower())
    return tuple(names)


class ThreadsAdapter(YtDlpAdapter):
    platform = "threads"
    display_name = "Threads"
    emoji = "🧵"
    hosts = frozenset({"threads.com", "www.threads.com", "threads.net", "www.threads.net"})
    short_hosts = frozenset()
    creator_fields = ("channel", "uploader_id", "uploader")

    def __init__(self, command: list[str] | None = None, extractors: tuple[str, ...] | None = None):
        super().__init__(command)
        # Injectable for tests; by default whatever the installed yt-dlp provides.
        self._extractors = extractors

    @property
    def extractors(self) -> tuple[str, ...]:  # type: ignore[override]
        if self._extractors is None:
            self._extractors = ytdlp_threads_extractors()
        return self._extractors

    def unavailable_reason(self) -> str | None:
        return None if self.extractors else MSG_UNAVAILABLE

    def parse(self, host: str, path: str, original_url: str) -> ParsedLink:
        m = _POST_RE.match(path)
        if m:
            user, code = m.group("user"), m.group("code")
            return ParsedLink(self.platform, original_url, post_url(user, code), code, "post")
        m = _SHORT_RE.match(path)
        if m:
            return ParsedLink(
                self.platform,
                original_url,
                f"https://www.threads.com/t/{m.group('code')}",
                None,
                "short",
            )
        raise UnsupportedUrl("not a Threads post URL")

    async def download(
        self, request: DownloadRequest, progress: ProgressCallback | None = None
    ) -> DownloadResult:
        reason = self.unavailable_reason()
        if reason:
            raise DownloadError(ErrorCode.UNSUPPORTED, "no Threads extractor in yt-dlp", reason)
        return await super().download(request, progress)
