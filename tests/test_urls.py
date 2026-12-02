"""URL recognition, normalisation, rejection and safe short-link resolution (unit tests)."""

from __future__ import annotations

import pytest

from app.downloaders import (
    DownloadError,
    ErrorCode,
    LinkParser,
    UnsafeUrl,
    UnsupportedUrl,
    default_adapters,
)
from app.downloaders.urls import extract_candidates


@pytest.fixture
def parser() -> LinkParser:
    return LinkParser(default_adapters())


@pytest.mark.parametrize(
    ("url", "canonical", "source_id"),
    [
        (
            "https://www.tiktok.com/@some.user/video/7301234567890123456",
            "https://www.tiktok.com/@some.user/video/7301234567890123456",
            "7301234567890123456",
        ),
        (
            "https://www.tiktok.com/@some.user/video/7301234567890123456?is_from_webapp=1&sender_device=pc&_r=1",
            "https://www.tiktok.com/@some.user/video/7301234567890123456",
            "7301234567890123456",
        ),
        (
            "tiktok.com/@user_1/video/7301234567890123456/",
            "https://www.tiktok.com/@user_1/video/7301234567890123456",
            "7301234567890123456",
        ),
        (
            "http://m.tiktok.com/v/7301234567890123456.html",
            "https://www.tiktok.com/@_/video/7301234567890123456",
            "7301234567890123456",
        ),
        (
            "https://www.tiktok.com/embed/v2/7301234567890123456",
            "https://www.tiktok.com/@_/video/7301234567890123456",
            "7301234567890123456",
        ),
        (
            "HTTPS://WWW.TIKTOK.COM/@User/video/7301234567890123456",
            "https://www.tiktok.com/@User/video/7301234567890123456",
            "7301234567890123456",
        ),
    ],
)
def test_tiktok_recognition_and_normalisation(parser, url, canonical, source_id):
    link = parser.parse(url)
    assert link.platform == "tiktok"
    assert link.canonical_url == canonical
    assert link.source_id == source_id
    assert not link.needs_resolution


@pytest.mark.parametrize(
    "url",
    [
        "https://vm.tiktok.com/ZMabcdEF1/",
        "https://vt.tiktok.com/ZSxyz123/",
        "https://www.tiktok.com/t/ZTRabc123/",
    ],
)
def test_tiktok_short_links_need_resolution(parser, url):
    link = parser.parse(url)
    assert link.platform == "tiktok"
    assert link.needs_resolution
    assert link.source_id is None
    assert link.canonical_url.startswith("https://")


@pytest.mark.parametrize(
    ("url", "canonical", "code"),
    [
        (
            "https://www.instagram.com/reel/C1a2B3c4D5e/",
            "https://www.instagram.com/reel/C1a2B3c4D5e/",
            "C1a2B3c4D5e",
        ),
        (
            "https://instagram.com/reels/C1a2B3c4D5e?igsh=MWQ1ZGUxMzBkMA==",
            "https://www.instagram.com/reel/C1a2B3c4D5e/",
            "C1a2B3c4D5e",
        ),
        (
            "https://www.instagram.com/p/C1a2B3c4D5e/?utm_source=ig_web_copy_link",
            "https://www.instagram.com/p/C1a2B3c4D5e/",
            "C1a2B3c4D5e",
        ),
        (
            "https://www.instagram.com/tv/C1a2B3c4D5e/",
            "https://www.instagram.com/reel/C1a2B3c4D5e/",
            "C1a2B3c4D5e",
        ),
        (
            "https://www.instagram.com/some.creator/reel/C1a2B3c4D5e/",
            "https://www.instagram.com/reel/C1a2B3c4D5e/",
            "C1a2B3c4D5e",
        ),
        (
            "https://www.instagram.com/some.creator/p/C1a2B3c4D5e",
            "https://www.instagram.com/p/C1a2B3c4D5e/",
            "C1a2B3c4D5e",
        ),
    ],
)
def test_instagram_recognition_and_normalisation(parser, url, canonical, code):
    link = parser.parse(url)
    assert link.platform == "instagram"
    assert link.canonical_url == canonical
    assert link.source_id == code


def test_instagram_share_link_needs_resolution(parser):
    link = parser.parse("https://www.instagram.com/share/reel/BAabc123XYZ/")
    assert link.needs_resolution and link.platform == "instagram"


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=abc",
        "https://example.com/@user/video/7301234567890123456",
        "https://www.tiktok.com/@user",
        "https://www.tiktok.com/@user/photo/7301234567890123456",
        "https://www.instagram.com/stories/someone/123/",
        "https://www.instagram.com/someone/",
        "https://www.instagram.com/explore/tags/cats/",
        "https://tiktok.com.evil.example/@u/video/7301234567890123456",
        "https://eviltiktok.com/@u/video/7301234567890123456",
    ],
)
def test_unsupported_urls_rejected(parser, url):
    with pytest.raises(UnsupportedUrl):
        parser.parse(url)


@pytest.mark.parametrize(
    "url",
    [
        "javascript://www.tiktok.com/@u/video/7301234567890123456",
        "file://www.tiktok.com/etc/passwd",
        "ftp://www.tiktok.com/@u/video/7301234567890123456",
        "https://user:pass@www.tiktok.com/@u/video/7301234567890123456",
        "https://www.tiktok.com@169.254.169.254/@u/video/7301234567890123456",
        "https://www.tiktok.com:8080/@u/video/7301234567890123456",
    ],
)
def test_unsafe_urls_rejected(parser, url):
    with pytest.raises((UnsafeUrl, UnsupportedUrl)):
        parser.parse(url)


def test_extract_from_shared_message_text(parser):
    text = (
        "Check this out! https://www.tiktok.com/@a.b/video/7301234567890123456?_t=8abc&_r=1 "
        "and also (https://www.instagram.com/reel/C1a2B3c4D5e/?igsh=xyz). lol"
    )
    links, rejected = parser.parse_message(text)
    assert [link.platform for link in links] == ["tiktok", "instagram"]
    assert links[1].canonical_url == "https://www.instagram.com/reel/C1a2B3c4D5e/"
    assert rejected == []


def test_duplicate_links_in_one_message_collapse(parser):
    text = (
        "https://www.tiktok.com/@a/video/7301234567890123456 "
        "https://www.tiktok.com/@a/video/7301234567890123456?x=1"
    )
    links, _ = parser.parse_message(text)
    assert len(links) == 1


def test_text_link_entities_are_considered(parser):
    links, _ = parser.parse_message("tap here", ["https://www.instagram.com/p/C1a2B3c4D5e/"])
    assert links and links[0].platform == "instagram"


def test_message_without_links(parser):
    assert parser.parse_message("hello there") == ([], [])
    assert extract_candidates(None) == []


# ---- short-link resolution ---------------------------------------------------------------


async def public_dns(host: str) -> list[str]:
    return ["93.184.216.34"]


async def test_short_link_resolves_to_canonical(parser):
    link = parser.parse("https://vm.tiktok.com/ZMabcdEF1/")

    async def fetch(url: str):
        assert url == "https://vm.tiktok.com/ZMabcdEF1/"
        return 301, "https://www.tiktok.com/@creator/video/7301234567890123456?_r=1&u_code=abc"

    resolved = await parser.resolve(link, fetch, public_dns)
    assert resolved.canonical_url == "https://www.tiktok.com/@creator/video/7301234567890123456"
    assert resolved.source_id == "7301234567890123456"
    assert resolved.original_url == "https://vm.tiktok.com/ZMabcdEF1/"


async def test_multi_hop_redirect(parser):
    link = parser.parse("https://vm.tiktok.com/ZMabcdEF1/")
    hops = iter(
        [
            (302, "https://www.tiktok.com/t/ZTRabc123/"),
            (301, "/@creator/video/7301234567890123456"),
        ]
    )

    async def fetch(url: str):
        return next(hops)

    resolved = await parser.resolve(link, fetch, public_dns)
    assert resolved.source_id == "7301234567890123456"


async def test_redirect_off_platform_is_rejected(parser):
    link = parser.parse("https://vm.tiktok.com/ZMabcdEF1/")

    async def fetch(url: str):
        return 302, "http://169.254.169.254/latest/meta-data/"

    with pytest.raises(UnsafeUrl):
        await parser.resolve(link, fetch, public_dns)


async def test_redirect_to_other_platform_is_rejected(parser):
    link = parser.parse("https://vm.tiktok.com/ZMabcdEF1/")

    async def fetch(url: str):
        return 302, "https://www.instagram.com/reel/C1a2B3c4D5e/"

    with pytest.raises(UnsafeUrl):
        await parser.resolve(link, fetch, public_dns)


async def test_short_link_on_private_ip_is_rejected(parser):
    link = parser.parse("https://vm.tiktok.com/ZMabcdEF1/")

    async def private_dns(host: str) -> list[str]:
        return ["10.0.0.5"]

    async def fetch(url: str):  # pragma: no cover - must not be reached
        raise AssertionError("fetch must not be called for private hosts")

    with pytest.raises(UnsafeUrl):
        await parser.resolve(link, fetch, private_dns)


async def test_redirect_loop_is_bounded(parser):
    link = parser.parse("https://vm.tiktok.com/ZMabcdEF1/")

    async def fetch(url: str):
        return 302, "https://vm.tiktok.com/ZMabcdEF1/"

    with pytest.raises(UnsafeUrl, match="too many redirects"):
        await parser.resolve(link, fetch, public_dns)


async def test_short_link_404_is_not_found(parser):
    link = parser.parse("https://vm.tiktok.com/ZMabcdEF1/")

    async def fetch(url: str):
        return 404, None

    with pytest.raises(DownloadError) as exc:
        await parser.resolve(link, fetch, public_dns)
    assert exc.value.code == ErrorCode.NOT_FOUND


async def test_non_short_links_are_not_fetched(parser):
    link = parser.parse("https://www.tiktok.com/@a/video/7301234567890123456")

    async def fetch(url: str):  # pragma: no cover
        raise AssertionError("should not fetch")

    assert await parser.resolve(link, fetch, public_dns) is link
