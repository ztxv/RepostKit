"""Reddit adapter (Reddit-hosted videos, including GIF-style silent videos).

Status (V2.3): **downloading is intentionally disabled.** Extraction proved unreliable
(Reddit refuses logged-out access from many networks) and demand was limited, so Reddit
now behaves like Threads: links are recognised and normalised, and RepostKit answers with
a short "not supported" note instead of starting a job. No yt-dlp or FFmpeg process runs,
no job is created and nothing is counted as a failure. The extraction code below is kept
intact so support can be restored by setting ``DOWNLOADS_ENABLED = True``.

Extraction is done by yt-dlp's built-in Reddit extractor. Recognised forms::

    reddit.com / www. / old. / new. / np. / m. / sh.reddit.com:
        /r/<sub>/comments/<id>[/<slug>[/<comment>]]     /comments/<id>[/...]
        /user/<name>/comments/<id>[/...]   /u/<name>/comments/<id>[/...]
        /gallery/<id>
        /r/<sub>/s/<code>       (mobile-app share link, resolved safely)
        /video/<id>             (intermediate hop of v.redd.it links)
    redd.it/<id>                (short post link: the post ID is in the URL)
    v.redd.it/<id>[/...]        (direct video link, resolved safely to its post)

Every form is normalised to ``https://www.reddit.com/comments/<id>/`` with the post ID as
the duplicate key, so the same post shared in different ways is collected once.

Safety: Reddit "link" posts can point at any website. yt-dlp would follow such links
with its generic extractor, so RepostKit restricts yt-dlp to the Reddit extractor: only
Reddit-hosted video is downloaded, and nothing outside Reddit is fetched on its behalf.
Posts that only *link* to a video elsewhere get a clear message instead.
"""

from __future__ import annotations

import re
from typing import Any

from app.downloaders.base import (
    DownloadError,
    DownloadRequest,
    DownloadResult,
    ErrorCode,
    ParsedLink,
    ProgressCallback,
    UnsupportedUrl,
)
from app.downloaders.ytdlp import YtDlpAdapter, classify_error
from app.utils.text import clean_text

_POST_ID = r"(?P<id>[a-z0-9]{4,10})"
_SUB = r"[A-Za-z0-9_]{2,21}"
_USER = r"[A-Za-z0-9_-]{3,20}"
_POST_RE = re.compile(
    rf"^/(?:r/(?P<sub>{_SUB})/|(?:user|u)/{_USER}/)?comments/{_POST_ID}"
    r"(?:/[^/]{0,300}(?:/[a-z0-9]{4,12})?)?/?$",
    re.IGNORECASE,
)
_GALLERY_RE = re.compile(rf"^/gallery/{_POST_ID}/?$", re.IGNORECASE)
_SHARE_RE = re.compile(rf"^/r/(?P<sub>{_SUB})/s/(?P<code>[A-Za-z0-9]{{4,20}})/?$")
_VIDEO_HOP_RE = re.compile(r"^/video/(?P<vid>[a-z0-9]{6,20})/?$", re.IGNORECASE)
_REDDIT_SHORT_RE = re.compile(rf"^/{_POST_ID}/?$", re.IGNORECASE)
_VREDDIT_RE = re.compile(r"^/(?P<vid>[a-z0-9]{6,20})(?:/[^/]*)?/?$", re.IGNORECASE)

REDDIT_HOSTS = frozenset(
    {
        "reddit.com",
        "www.reddit.com",
        "old.reddit.com",
        "new.reddit.com",
        "np.reddit.com",
        "m.reddit.com",
        "sh.reddit.com",
    }
)

MSG_EXTERNAL = (
    "This Reddit post doesn't contain a Reddit-hosted video (it's text, an image, or a "
    "link to another site). If it links to a TikTok, Instagram or X video, share that link "
    "instead."
)
MSG_LOGIN = (
    "Reddit asked for a login. This happens for private or quarantined communities, and "
    "Reddit also refuses logged-out access from some networks (VPNs, servers). See "
    "docs/TROUBLESHOOTING.md → Reddit."
)
MSG_FFMPEG = (
    "This Reddit video stores its audio separately, and FFmpeg is needed to combine them. "
    "Install FFmpeg (see README) and retry."
)
MSG_PROCESSING = "Reddit is still processing this video. Try again in a few minutes."
MSG_DISABLED = "Video downloading from Reddit is not currently supported by RepostKit."

# V2.3: Reddit links are recognised, but not downloaded (see the module docstring).
DOWNLOADS_ENABLED = False


def post_url(post_id: str) -> str:
    return f"https://www.reddit.com/comments/{post_id.lower()}/"


class RedditAdapter(YtDlpAdapter):
    platform = "reddit"
    display_name = "Reddit"
    emoji = "👽"
    hosts = REDDIT_HOSTS | {"redd.it", "v.redd.it"}
    short_hosts = frozenset({"v.redd.it"})
    creator_fields = ("uploader",)
    # Only Reddit itself: never follow a link post to an arbitrary site (SSRF safety).
    extractors = ("reddit",)

    def __init__(self, command: list[str] | None = None, enabled: bool | None = None) -> None:
        super().__init__(command)
        # Injectable for tests of the (dormant) extraction path.
        self.enabled = DOWNLOADS_ENABLED if enabled is None else enabled

    def unavailable_reason(self) -> str | None:
        return None if self.enabled else MSG_DISABLED

    def parse(self, host: str, path: str, original_url: str) -> ParsedLink:
        if host == "v.redd.it":
            m = _VREDDIT_RE.match(path)
            if not m:
                raise UnsupportedUrl("unrecognised v.redd.it link")
            return ParsedLink(
                self.platform, original_url, f"https://v.redd.it/{m.group('vid')}", None, "short"
            )
        if host == "redd.it":
            m = _REDDIT_SHORT_RE.match(path)
            if not m:
                raise UnsupportedUrl("unrecognised redd.it link")
            post_id = m.group("id").lower()
            return ParsedLink(self.platform, original_url, post_url(post_id), post_id, "post")
        for pattern in (_POST_RE, _GALLERY_RE):
            m = pattern.match(path)
            if m:
                post_id = m.group("id").lower()
                return ParsedLink(self.platform, original_url, post_url(post_id), post_id, "post")
        m = _SHARE_RE.match(path)
        if m:
            return ParsedLink(
                self.platform,
                original_url,
                f"https://www.reddit.com/r/{m.group('sub')}/s/{m.group('code')}",
                None,
                "short",
            )
        m = _VIDEO_HOP_RE.match(path)
        if m:
            return ParsedLink(
                self.platform,
                original_url,
                f"https://www.reddit.com/video/{m.group('vid')}",
                None,
                "short",
            )
        raise UnsupportedUrl("not a Reddit post URL")

    def parse_info(self, info: dict[str, Any]) -> dict[str, Any]:
        meta = super().parse_info(info)
        # yt-dlp's "id" is the v.redd.it video ID; the post ID is the stable duplicate key.
        post_id = info.get("display_id") or info.get("id")
        meta["source_id"] = str(post_id).lower() if post_id else None
        title = info.get("alt_title") or info.get("title")
        body = info.get("description")
        caption = "\n\n".join(p for p in (title, body) if p)
        meta["caption"] = clean_text(caption, 4000) if caption else None
        sub = info.get("channel_id")
        meta["community"] = f"r/{clean_text(str(sub), 40)}" if sub else None
        has_audio = info.get("acodec") not in (None, "none") or any(
            f.get("acodec") not in (None, "none") for f in info.get("requested_formats") or []
        )
        meta["extra"] = {"has_audio": has_audio}
        return meta

    async def download(
        self, request: DownloadRequest, progress: ProgressCallback | None = None
    ) -> DownloadResult:
        if not self.enabled:
            # Only reachable for a job created before V2.3 or via a t.co link that turned out
            # to point at Reddit; it is refused without running yt-dlp and never retried.
            raise DownloadError(
                ErrorCode.UNSUPPORTED, "Reddit downloads are disabled", MSG_DISABLED
            )
        try:
            return await super().download(request, progress)
        except DownloadError as exc:
            raise reddit_error(exc, can_merge=self.can_merge(request)) from None


def reddit_error(exc: DownloadError, *, can_merge: bool = True) -> DownloadError:
    """Re-word yt-dlp failures in Reddit terms (codes stay the same where they fit)."""
    low = exc.detail.lower()
    if "no suitable extractor" in low or "unsupported url" in low or "no media found" in low:
        return DownloadError(ErrorCode.NO_VIDEO, exc.detail, MSG_EXTERNAL)
    if "this video is processing" in low:
        return DownloadError(ErrorCode.NO_VIDEO, exc.detail, MSG_PROCESSING)
    if "requested format is not available" in low and not can_merge:
        return DownloadError(ErrorCode.EXTRACTION_FAILED, exc.detail, MSG_FFMPEG)
    if exc.code == ErrorCode.LOGIN_REQUIRED or "authentication is required" in low:
        return DownloadError(ErrorCode.LOGIN_REQUIRED, exc.detail, MSG_LOGIN)
    return exc


__all__ = [
    "DOWNLOADS_ENABLED",
    "MSG_DISABLED",
    "RedditAdapter",
    "classify_error",
    "post_url",
    "reddit_error",
]
