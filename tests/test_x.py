"""X / Twitter: URL recognition, normalisation, safe t.co handling, adapter and pipeline."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from app.database import JobStatus
from app.downloaders import (
    DownloadError,
    DownloadRequest,
    ErrorCode,
    LinkParser,
    UnsafeUrl,
    UnsupportedUrl,
    XAdapter,
    default_adapters,
    platform_name,
)
from app.downloaders.urls import meta_refresh_target
from app.downloaders.x import item_source_id, status_url
from app.downloaders.ytdlp import classify_error
from tests.conftest import create_item, make_video, requires_ffmpeg

FAKE = Path(__file__).with_name("fake_ytdlp.py")


@pytest.fixture
def parser() -> LinkParser:
    return LinkParser(default_adapters())


# ---- recognition & normalisation ---------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "canonical", "source_id"),
    [
        (
            "https://x.com/NASA/status/1856000000000000001",
            "https://x.com/NASA/status/1856000000000000001",
            "1856000000000000001",
        ),
        (
            "https://twitter.com/NASA/status/1856000000000000001?s=20&t=AbCdEf",
            "https://x.com/NASA/status/1856000000000000001",
            "1856000000000000001",
        ),
        (
            "https://mobile.twitter.com/some_user/status/1856000000000000001/",
            "https://x.com/some_user/status/1856000000000000001",
            "1856000000000000001",
        ),
        (
            "https://m.twitter.com/some_user/statuses/1856000000000000001",
            "https://x.com/some_user/status/1856000000000000001",
            "1856000000000000001",
        ),
        (
            "https://www.x.com/i/web/status/1856000000000000001",
            "https://x.com/i/status/1856000000000000001",
            "1856000000000000001",
        ),
        (
            "x.com/i/status/1856000000000000001",
            "https://x.com/i/status/1856000000000000001",
            "1856000000000000001",
        ),
        (
            "https://x.com/user/status/1856000000000000001/video/1",
            "https://x.com/user/status/1856000000000000001",
            "1856000000000000001",
        ),
        (
            "https://x.com/user/status/1856000000000000001/photo/1?ref_src=twsrc%5Etfw",
            "https://x.com/user/status/1856000000000000001",
            "1856000000000000001",
        ),
        (
            "https://twitter.com/statuses/1856000000000000001",
            "https://x.com/i/status/1856000000000000001",
            "1856000000000000001",
        ),
        (
            "HTTPS://X.COM/User/status/1856000000000000001#fragment",
            "https://x.com/User/status/1856000000000000001",
            "1856000000000000001",
        ),
    ],
)
def test_x_recognition_and_normalisation(parser, url, canonical, source_id):
    link = parser.parse(url)
    assert link.platform == "x"
    assert link.canonical_url == canonical
    assert link.source_id == source_id
    assert not link.needs_resolution


def test_x_second_video_is_a_separate_item(parser):
    link = parser.parse("https://x.com/user/status/1856000000000000001/video/2")
    assert link.canonical_url == "https://x.com/user/status/1856000000000000001/video/2"
    assert link.source_id == "1856000000000000001/2"
    assert parser.parse(link.canonical_url).source_id == link.source_id  # round-trips


@pytest.mark.parametrize(
    "url",
    [
        "https://x.com/home",
        "https://x.com/NASA",
        "https://x.com/search?q=video",
        "https://x.com/i/spaces/1abcdefgh",
        "https://twitter.com/user/status/notanumber",
        "https://x.com/user/status/1856000000000000001/video/9",
        "https://t.co/",
    ],
)
def test_x_non_post_urls_rejected(parser, url):
    with pytest.raises(UnsupportedUrl):
        parser.parse(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://x.com.evil.example/user/status/1856000000000000001",
        "https://evilx.com/user/status/1856000000000000001",
        "https://fox.com/user/status/1856000000000000001",
    ],
)
def test_lookalike_hosts_rejected(parser, url):
    with pytest.raises((UnsupportedUrl, UnsafeUrl)):
        parser.parse(url)


def test_x_credentials_and_ports_rejected(parser):
    with pytest.raises(UnsafeUrl):
        parser.parse("https://user:pw@x.com/u/status/1856000000000000001")
    with pytest.raises(UnsafeUrl):
        parser.parse("https://x.com:8443/u/status/1856000000000000001")


def test_x_reserved_path_is_not_a_username(parser):
    link = parser.parse("https://x.com/i/status/1856000000000000001")
    assert link.canonical_url == "https://x.com/i/status/1856000000000000001"


def test_t_co_is_a_short_link(parser):
    link = parser.parse("https://t.co/AbCdEf1234")
    assert link.platform == "x" and link.needs_resolution
    assert link.canonical_url == "https://t.co/AbCdEf1234"


def test_urls_embedded_in_shared_messages(parser):
    text = (
        "Look at this 🔥 https://x.com/creator/status/1856000000000000001?s=46&t=xyz "
        "and also twitter.com/other/status/1856000000000000002, plus t.co/AbCdEf1234."
    )
    links, rejected = parser.parse_message(text)
    assert [link.source_id for link in links] == [
        "1856000000000000001",
        "1856000000000000002",
        None,
    ]
    assert rejected == []


def test_same_post_via_x_and_twitter_is_one_link(parser):
    links, _ = parser.parse_message(
        "https://x.com/a/status/1856000000000000001 https://twitter.com/a/status/1856000000000000001"
    )
    assert len(links) == 1


def test_helpers():
    assert status_url("123456") == "https://x.com/i/status/123456"
    assert status_url("123456", "bob", 3) == "https://x.com/bob/status/123456/video/3"
    assert item_source_id("123456", 1) == "123456"
    assert item_source_id("123456", 2) == "123456/2"
    assert platform_name("x") == "X (Twitter)"


# ---- safe t.co resolution ----------------------------------------------------------------


async def _public(host: str) -> list[str]:
    return ["104.244.42.1"]


def _fetcher(chain: dict[str, tuple[int, str | None]]):
    seen: list[str] = []

    async def fetch(url: str) -> tuple[int, str | None]:
        seen.append(url)
        return chain[url]

    fetch.seen = seen  # type: ignore[attr-defined]
    return fetch


async def test_t_co_resolves_to_x_post(parser):
    fetch = _fetcher(
        {"https://t.co/AbCdEf1234": (301, "https://x.com/user/status/1856000000000000001/video/1")}
    )
    link = await parser.resolve(parser.parse("https://t.co/AbCdEf1234"), fetch, _public)
    assert link.platform == "x"
    assert link.source_id == "1856000000000000001"
    assert link.original_url == "https://t.co/AbCdEf1234"


async def test_t_co_may_lead_to_another_supported_platform(parser):
    fetch = _fetcher(
        {"https://t.co/AbCdEf1234": (301, "https://www.tiktok.com/@a/video/7301234567890123456")}
    )
    link = await parser.resolve(parser.parse("https://t.co/AbCdEf1234"), fetch, _public)
    assert link.platform == "tiktok"


async def test_t_co_to_unsupported_site_is_rejected_not_fetched(parser):
    fetch = _fetcher({"https://t.co/AbCdEf1234": (301, "https://example.com/article")})
    with pytest.raises(UnsupportedUrl):
        await parser.resolve(parser.parse("https://t.co/AbCdEf1234"), fetch, _public)
    assert fetch.seen == ["https://t.co/AbCdEf1234"]  # type: ignore[attr-defined]


async def test_t_co_https_downgrade_blocked(parser):
    fetch = _fetcher(
        {
            "https://t.co/AbCdEf1234": (301, "http://t.co/Other12345"),
        }
    )
    with pytest.raises(UnsafeUrl):
        await parser.resolve(parser.parse("https://t.co/AbCdEf1234"), fetch, _public)


async def test_t_co_private_address_blocked(parser):
    async def private(host: str) -> list[str]:
        return ["10.0.0.5"]

    fetch = _fetcher({})
    with pytest.raises(UnsafeUrl):
        await parser.resolve(parser.parse("https://t.co/AbCdEf1234"), fetch, private)
    assert fetch.seen == []  # type: ignore[attr-defined]


async def test_t_co_redirect_loop_bounded(parser):
    fetch = _fetcher({"https://t.co/AbCdEf1234": (301, "https://t.co/AbCdEf1234")})
    with pytest.raises(UnsafeUrl):
        await parser.resolve(parser.parse("https://t.co/AbCdEf1234"), fetch, _public)


async def test_t_co_not_found(parser):
    fetch = _fetcher({"https://t.co/AbCdEf1234": (404, None)})
    with pytest.raises(DownloadError) as exc:
        await parser.resolve(parser.parse("https://t.co/AbCdEf1234"), fetch, _public)
    assert exc.value.code == ErrorCode.NOT_FOUND


def test_meta_refresh_parsing():
    html = (
        '<head><meta name="referrer" content="always">'
        '<noscript><META http-equiv="refresh" '
        'content="0;URL=https://x.com/u/status/1856000000000000001/video/1?a=1&amp;b=2">'
        "</noscript></head>"
    )
    assert meta_refresh_target(html) == "https://x.com/u/status/1856000000000000001/video/1?a=1&b=2"
    assert meta_refresh_target("<html>nothing</html>") is None


# ---- adapter ----------------------------------------------------------------------------


def test_x_parse_info_uses_post_id_and_counts_videos():
    adapter = XAdapter()
    meta = adapter.parse_info(
        {
            "id": "1856000000000099999",  # yt-dlp's per-video id
            "display_id": "1856000000000000001",
            "uploader": "NASA",
            "uploader_id": "nasa_handle",
            "description": "Launch day 🚀",
            "duration": 12.5,
            "width": 1280,
            "height": 720,
            "playlist_count": 3,
        }
    )
    assert meta["source_id"] == "1856000000000000001"
    assert meta["creator"] == "nasa_handle"
    assert meta["caption"] == "Launch day 🚀"
    assert meta["extra"] == {"media_count": 3}


def test_x_parse_info_single_video():
    meta = XAdapter().parse_info({"id": "1", "display_id": "1856000000000000001"})
    assert meta["extra"] == {}


def test_x_build_args_take_first_video_by_default(tmp_path):
    adapter = XAdapter(command=["ytdlp"])
    args = adapter.build_args(
        DownloadRequest(url="https://x.com/u/status/1856000000000000001", workdir=tmp_path)
    )
    assert "--playlist-items" in args and args[args.index("--playlist-items") + 1] == "1"
    assert args[-2:] == ["--", "https://x.com/u/status/1856000000000000001"]


@pytest.mark.parametrize(
    ("stderr", "code"),
    [
        (
            "ERROR: [twitter] 185: NSFW tweet requires authentication. Use --cookies",
            "LOGIN_REQUIRED",
        ),
        ("ERROR: [twitter] 185: You are not authorized to view this protected tweet", "PRIVATE"),
        ("ERROR: [twitter] 185: Requested tweet is unavailable", "NOT_FOUND"),
        ("ERROR: [twitter] 185: No video could be found in this tweet", "NO_VIDEO"),
        ("ERROR: [twitter] 185: Video #3 is unavailable", "NO_VIDEO"),
        ("ERROR: [twitter] 185: Media #2 is not a video", "NO_VIDEO"),
        ("ERROR: [twitter] Unable to download JSON metadata: HTTP Error 429", "RATE_LIMITED"),
    ],
)
def test_x_error_classification(stderr, code):
    assert classify_error(stderr, 1).code == code


async def test_x_adapter_with_fake_ytdlp(tmp_path):
    adapter = XAdapter(command=[sys.executable, str(FAKE)])
    result = await adapter.download(
        DownloadRequest(url="https://x.com/u/status/1856000000000000001", workdir=tmp_path)
    )
    assert result.file_path.is_file()
    assert result.source_id == "1856000000000000001"
    assert result.creator == "fake_x_user"
    assert result.extra == {"media_count": 2}


async def test_x_restricted_post_is_reported_cleanly(tmp_path):
    adapter = XAdapter(command=[sys.executable, str(FAKE)])
    with pytest.raises(DownloadError) as exc:
        await adapter.download(
            DownloadRequest(url="https://x.com/u/status/1856000000000000666", workdir=tmp_path)
        )
    assert exc.value.code == ErrorCode.LOGIN_REQUIRED


# ---- duplicates across platforms ---------------------------------------------------------


async def test_duplicate_detection_is_per_platform(repos):
    same_id = "1856000000000000001"
    await create_item(
        repos,
        platform="x",
        source_id=same_id,
        canonical_url=f"https://x.com/u/status/{same_id}",
        original_url=f"https://x.com/u/status/{same_id}",
    )
    assert await repos.media.find_duplicate("x", same_id, "https://x.com/i/status/" + same_id)
    # Same numeric id on another platform is a different video.
    assert await repos.media.find_duplicate("tiktok", same_id, "https://other") is None
    # Second video in the same post is not a duplicate of the first.
    assert await repos.media.find_duplicate("x", f"{same_id}/2", "https://x.com/v2") is None


async def test_x_platform_filter_in_library(repos):
    await create_item(repos, platform="x", source_id="1856000000000000001")
    await create_item(repos, source_id="7000000000000000002")
    assert await repos.media.count(None, "x") == 1
    assert await repos.media.count(None, "tiktok") == 1


# ---- pipeline integration (scripted X adapter, real FFmpeg) -------------------------------


class ScriptedX(XAdapter):
    def __init__(self, video: Path) -> None:
        super().__init__()
        self.video = video
        self.urls: list[str] = []
        self.fail_with: DownloadError | None = None

    async def download(self, request, progress=None):  # type: ignore[no-untyped-def]
        import shutil

        from app.downloaders import DownloadResult

        self.urls.append(request.url)
        if self.fail_with:
            raise self.fail_with
        target = request.workdir / "media.mp4"
        shutil.copyfile(self.video, target)
        return DownloadResult(
            file_path=target,
            source_id="1856000000000000001",
            creator="x_creator",
            caption="post text",
            extra={"media_count": 2},
        )


@requires_ffmpeg
async def test_x_pipeline_collects_and_deduplicates(
    repos, settings, storage, captions, media_tools, tmp_path
):
    from app.services.downloads import DownloadService, PipelineConfig

    video = make_video(tmp_path / "src.mp4", seconds=2)
    adapter = ScriptedX(video)
    parser = LinkParser([adapter])
    svc = DownloadService(
        repos=repos,
        parser=parser,
        media_tools=media_tools,
        storage=storage,
        settings=settings,
        captions=captions,
        config=PipelineConfig(),
        retry_delays=(0, 0),
    )

    async def run(url: str):  # type: ignore[no-untyped-def]
        job = await svc.submit(parser.parse(url), chat_id=None)
        svc.start(job.id)
        await svc.wait_idle()
        return await repos.jobs.require(job.id)

    first = await run("https://twitter.com/x_creator/status/1856000000000000001?s=20")
    assert first.job_status == JobStatus.DONE
    item = await repos.media.require(first.media_id)
    assert item.platform == "x" and item.source_id == "1856000000000000001"
    assert item.media_count == 2 and item.creator == "x_creator"
    assert item.canonical_url == "https://x.com/x_creator/status/1856000000000000001"

    again = await run("https://x.com/x_creator/status/1856000000000000001")
    assert again.job_status == JobStatus.DUPLICATE and again.duplicate_of == item.id

    # Video 2 of the same post: a separate item (same bytes here, so the file hash flags it).
    second = await run("https://x.com/x_creator/status/1856000000000000001/video/2")
    assert adapter.urls[-1].endswith("/video/2")
    assert second.job_status == JobStatus.DUPLICATE  # identical file content in this test

    adapter.fail_with = DownloadError(
        ErrorCode.LOGIN_REQUIRED, "NSFW tweet requires authentication"
    )
    failed = await run("https://x.com/x_creator/status/1856000000000000777")
    assert failed.job_status == JobStatus.FAILED and failed.error_code == "LOGIN_REQUIRED"
    assert failed.url == "https://x.com/x_creator/status/1856000000000000777"  # URL preserved
    adapter.fail_with = None
    adapter.video = make_video(tmp_path / "other.mp4", seconds=3)
    assert await svc.retry(failed.id)
    await svc.wait_idle()
    assert (await repos.jobs.require(failed.id)).job_status == JobStatus.DONE


def test_nth_video_uses_playlist_index(tmp_path):
    adapter = XAdapter(command=["ytdlp"])
    args = adapter.build_args(
        DownloadRequest(url="https://x.com/u/status/1856000000000000001/video/3", workdir=tmp_path)
    )
    assert args[args.index("--playlist-items") + 1] == "3"
    assert args[-1] == "https://x.com/u/status/1856000000000000001"
