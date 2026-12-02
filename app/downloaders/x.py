"""X / Twitter adapter (videos and GIF-style videos in posts; images-only posts are rejected).

Recognised forms (any of x.com, twitter.com, their www./mobile./m. variants)::

    /<user>/status/<id>            /<user>/statuses/<id>
    /i/status/<id>                 /i/web/status/<id>
    .../status/<id>/video/<n>      .../status/<id>/photo/<n>  (n = media number in the post)

``t.co`` short links are resolved safely (see ``LinkParser.resolve``). Posts with several
videos are collected one video at a time: the first by default, the others on request
(``/video/<n>`` = the n-th *video* of the post), so each video is its own library item
with its own duplicate key.
"""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Any

from app.downloaders.base import DownloadRequest, ParsedLink, UnsupportedUrl
from app.downloaders.ytdlp import YtDlpAdapter

_ID = r"(?P<id>\d{5,25})"
_USER = r"(?P<user>[A-Za-z0-9_]{1,30})"
_INDEX = r"(?:/(?:video|photo)/(?P<index>[1-9]\d?))?"
_STATUS_RE = re.compile(rf"^/(?:i/web|i|{_USER})/status(?:es)?/{_ID}{_INDEX}/?$")
_LEGACY_RE = re.compile(rf"^/statuses/{_ID}/?$")
_SHORT_RE = re.compile(r"^/(?P<code>[A-Za-z0-9]{4,20})/?$")
# First path segments that are X features, never usernames.
_RESERVED = {"i", "home", "explore", "search", "settings", "messages", "notifications", "hashtag"}

MAX_MEDIA_PER_POST = 4  # X allows up to four media items per post
_CANONICAL_INDEX_RE = re.compile(
    r"^(?P<base>https://x\.com/[A-Za-z0-9_]{1,30}/status/\d{5,25})/video/(?P<index>[1-9]\d?)$"
)


def status_url(post_id: str, user: str | None = None, index: int | None = None) -> str:
    base = f"https://x.com/{user or 'i'}/status/{post_id}"
    return f"{base}/video/{index}" if index and index > 1 else base


def item_source_id(post_id: str, index: int | None) -> str:
    """Duplicate key: the post ID for the first video, ``<id>/<n>`` for the others."""
    return post_id if not index or index <= 1 else f"{post_id}/{index}"


class XAdapter(YtDlpAdapter):
    platform = "x"
    display_name = "X (Twitter)"
    emoji = "𝕏"
    hosts = frozenset(
        {
            "x.com",
            "www.x.com",
            "mobile.x.com",
            "m.x.com",
            "twitter.com",
            "www.twitter.com",
            "mobile.twitter.com",
            "m.twitter.com",
            "t.co",
        }
    )
    short_hosts = frozenset({"t.co"})
    # t.co is X's general-purpose shortener: it may legitimately lead to another
    # supported platform (e.g. a TikTok link inside a post).
    generic_shortener = True
    creator_fields = ("uploader_id", "channel", "uploader")

    def parse(self, host: str, path: str, original_url: str) -> ParsedLink:
        if host in self.short_hosts:
            m = _SHORT_RE.match(path)
            if not m:
                raise UnsupportedUrl("unrecognised t.co short link")
            return ParsedLink(
                self.platform, original_url, f"https://t.co/{m.group('code')}", None, "short"
            )
        m = _STATUS_RE.match(path)
        if m:
            user = m.group("user")
            if user and user.lower() in _RESERVED:
                user = None
            post_id = m.group("id")
            index = int(m.group("index")) if m.group("index") else None
            if index and index > MAX_MEDIA_PER_POST:
                raise UnsupportedUrl("media number out of range for an X post")
            return ParsedLink(
                self.platform,
                original_url,
                status_url(post_id, user, index),
                item_source_id(post_id, index),
                "post",
            )
        m = _LEGACY_RE.match(path)
        if m:
            post_id = m.group("id")
            return ParsedLink(self.platform, original_url, status_url(post_id), post_id, "post")
        raise UnsupportedUrl("not an X/Twitter post URL")

    def build_args(self, request: DownloadRequest) -> list[str]:
        """Select the Nth *video* of a post via ``--playlist-items``.

        yt-dlp's own ``/video/N`` URL suffix counts every media item (photos included),
        whereas its playlist for a post contains only the videos — which is what
        RepostKit's "video N of M" means. So ``…/status/<id>/video/N`` is downloaded as
        the post URL with ``--playlist-items N``.
        """
        url = request.url
        index = 1
        m = _CANONICAL_INDEX_RE.match(url)
        if m:
            url, index = m.group("base"), int(m.group("index"))
        args = super().build_args(replace(request, url=url))
        pos = args.index("--playlist-items")
        args[pos + 1] = str(index)
        return args

    def parse_info(self, info: dict[str, Any]) -> dict[str, Any]:
        meta = super().parse_info(info)
        # yt-dlp's per-video IDs differ from the post ID; the post ID is the stable key.
        post_id = info.get("display_id") or info.get("id")
        meta["source_id"] = str(post_id) if post_id else None
        count = info.get("playlist_count") or info.get("n_entries")
        try:
            meta_count = int(count) if count else None
        except (TypeError, ValueError):
            meta_count = None
        meta["extra"] = {"media_count": meta_count} if meta_count and meta_count > 1 else {}
        return meta
