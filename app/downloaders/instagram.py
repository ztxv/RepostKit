"""Instagram adapter (Reels and video posts; stories/profiles are not supported)."""

from __future__ import annotations

import re

from app.downloaders.base import ParsedLink, UnsupportedUrl
from app.downloaders.ytdlp import YtDlpAdapter

_CODE = r"(?P<code>[A-Za-z0-9_-]{5,64})"
_MEDIA_RE = re.compile(rf"^/(?:(?P<user>[A-Za-z0-9._]{{1,30}})/)?(?P<kind>reels?|p|tv)/{_CODE}/?$")
_SHARE_RE = re.compile(rf"^/share/(?:(?:reel|p)/)?{_CODE}/?$")
_RESERVED_USERS = {"share", "stories", "explore", "accounts", "direct", "reels"}


class InstagramAdapter(YtDlpAdapter):
    platform = "instagram"
    display_name = "Instagram"
    emoji = "📸"
    hosts = frozenset({"instagram.com", "www.instagram.com", "m.instagram.com"})
    # Instagram usernames live in the "channel" field; "uploader" is the display name.
    creator_fields = ("channel", "uploader_id", "uploader")

    def parse(self, host: str, path: str, original_url: str) -> ParsedLink:
        m = _SHARE_RE.match(path)
        if m:
            return ParsedLink(
                self.platform,
                original_url,
                f"https://www.instagram.com{path.rstrip('/')}/",
                None,
                "short",
            )
        m = _MEDIA_RE.match(path)
        if m and (m.group("user") or "") not in _RESERVED_USERS:
            code = m.group("code")
            kind = m.group("kind")
            if kind == "p":
                return ParsedLink(
                    self.platform,
                    original_url,
                    f"https://www.instagram.com/p/{code}/",
                    code,
                    "post",
                )
            return ParsedLink(
                self.platform, original_url, f"https://www.instagram.com/reel/{code}/", code, "reel"
            )
        if path.startswith("/stories/"):
            raise UnsupportedUrl("Instagram stories are not supported")
        raise UnsupportedUrl("not an Instagram Reel or post URL")
