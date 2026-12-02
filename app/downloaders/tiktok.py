"""TikTok adapter (videos; photo/slideshow posts are not supported in V1)."""

from __future__ import annotations

import re

from app.downloaders.base import ParsedLink, UnsupportedUrl
from app.downloaders.ytdlp import YtDlpAdapter

_VIDEO_RE = re.compile(r"^/@(?P<user>[\w.-]{1,64})/video/(?P<id>\d{6,25})/?$")
_SHARE_RE = re.compile(r"^/share/video/(?P<id>\d{6,25})/?$")
_EMBED_RE = re.compile(r"^/embed(?:/v2)?/(?P<id>\d{6,25})/?$")
_V_RE = re.compile(r"^/v/(?P<id>\d{6,25})(?:\.html)?/?$")
_SHORT_PATH_RE = re.compile(r"^/(?:t/)?(?P<code>[A-Za-z0-9_-]{4,32})/?$")
_PHOTO_RE = re.compile(r"^/@[\w.-]+/photo/\d+")


class TikTokAdapter(YtDlpAdapter):
    platform = "tiktok"
    display_name = "TikTok"
    emoji = "🎵"
    hosts = frozenset(
        {"tiktok.com", "www.tiktok.com", "m.tiktok.com", "vm.tiktok.com", "vt.tiktok.com"}
    )
    short_hosts = frozenset({"vm.tiktok.com", "vt.tiktok.com"})
    creator_fields = ("uploader", "channel", "uploader_id")

    @staticmethod
    def canonical(video_id: str, user: str | None = None) -> str:
        # Same shape yt-dlp itself uses; "_" stands in for an unknown username.
        return f"https://www.tiktok.com/@{user or '_'}/video/{video_id}"

    def parse(self, host: str, path: str, original_url: str) -> ParsedLink:
        if host in self.short_hosts:
            m = _SHORT_PATH_RE.match(path)
            if not m:
                raise UnsupportedUrl("unrecognised TikTok short link")
            return ParsedLink(
                self.platform, original_url, f"https://{host}/{m.group('code')}/", None, "short"
            )
        if path.startswith("/t/"):
            m = _SHORT_PATH_RE.match(path)
            if not m:
                raise UnsupportedUrl("unrecognised TikTok short link")
            return ParsedLink(
                self.platform,
                original_url,
                f"https://www.tiktok.com/t/{m.group('code')}/",
                None,
                "short",
            )
        if _PHOTO_RE.match(path):
            raise UnsupportedUrl("TikTok photo posts are not supported (videos only)")
        m = _VIDEO_RE.match(path)
        if m:
            vid, user = m.group("id"), m.group("user")
            return ParsedLink(self.platform, original_url, self.canonical(vid, user), vid, "video")
        for pattern in (_SHARE_RE, _EMBED_RE, _V_RE):
            m = pattern.match(path)
            if m:
                vid = m.group("id")
                return ParsedLink(self.platform, original_url, self.canonical(vid), vid, "video")
        raise UnsupportedUrl("not a TikTok video URL")
