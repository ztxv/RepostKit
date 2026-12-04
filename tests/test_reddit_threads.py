"""V2.2 platforms: Reddit (implemented via yt-dlp) and Threads (recognised; collection
unavailable until a legitimate extractor exists).

Everything here runs offline: a scripted stand-in replaces yt-dlp and short links are
resolved against scripted HTTP answers. These tests prove RepostKit's own logic (URL
handling, safety, metadata, error wording, pipeline integration); they do not prove that
Reddit or Threads currently serve a given video — see tests/test_live_smoke.py for that.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.downloaders import (
    PLATFORM_NAMES,
    DownloadError,
    DownloadRequest,
    ErrorCode,
    LinkParser,
    RedditAdapter,
    ThreadsAdapter,
    UnsafeUrl,
    UnsupportedUrl,
    creator_handle,
    default_adapters,
    platform_name,
)
from app.downloaders.ytdlp import build_format_args
from app.services.captions import CaptionContext, render_template
from tests.conftest import FFMPEG, FFPROBE, make_video, requires_ffmpeg

FAKE = Path(__file__).with_name("fake_ytdlp.py")
PUBLIC = ["151.101.1.140"]


@pytest.fixture
def parser() -> LinkParser:
    # Threads with no extractor (the real state of yt-dlp 2026.11.23).
    adapters = [a for a in default_adapters() if a.platform != "threads"]
    return LinkParser([*adapters, ThreadsAdapter(extractors=())])


async def public(_host: str) -> list[str]:
    return PUBLIC


def scripted(answers: dict[str, tuple[int, str | None]]):
    seen: list[str] = []

    async def fetch(url: str) -> tuple[int, str | None]:
        seen.append(url)
        return answers[url]

    fetch.seen = seen  # type: ignore[attr-defined]
    return fetch


# ---- Reddit: URL recognition & normalisation ---------------------------------------------

CANON = "https://www.reddit.com/comments/6rrwyj/"


@pytest.mark.parametrize(
    "url",
    [
        "https://www.reddit.com/r/videos/comments/6rrwyj/that_small_heart_attack/",
        "https://reddit.com/r/videos/comments/6rrwyj/that_small_heart_attack",
        "https://old.reddit.com/r/videos/comments/6rrwyj/that_small_heart_attack/",
        "https://new.reddit.com/r/videos/comments/6rrwyj/",
        "https://np.reddit.com/r/videos/comments/6rrwyj/",
        "https://m.reddit.com/r/videos/comments/6rrwyj/x/",
        "https://sh.reddit.com/r/videos/comments/6rrwyj/x/",
        "https://www.reddit.com/comments/6rrwyj",
        "https://www.reddit.com/r/videos/comments/6rrwyj/slug/dl4abcd/",  # comment permalink
        "https://www.reddit.com/r/videos/comments/6rrwyj/slug/?utm_source=share&utm_medium=ios",
        "https://www.reddit.com/user/someone/comments/6rrwyj/slug/",
        "https://www.reddit.com/u/someone/comments/6rrwyj/",
        "https://redd.it/6rrwyj",
        "https://www.reddit.com/gallery/6rrwyj",
        "www.reddit.com/r/videos/comments/6RRWYJ/",
    ],
)
def test_reddit_post_urls_normalise_to_one_canonical_form(parser, url):
    link = parser.parse(url)
    assert link.platform == "reddit"
    assert link.canonical_url == CANON
    assert link.source_id == "6rrwyj"
    assert not link.needs_resolution


@pytest.mark.parametrize(
    ("url", "canonical"),
    [
        (
            "https://www.reddit.com/r/funny/s/AbCdEf1234",
            "https://www.reddit.com/r/funny/s/AbCdEf1234",
        ),
        ("https://v.redd.it/zv89llsvexdz", "https://v.redd.it/zv89llsvexdz"),
        ("https://v.redd.it/zv89llsvexdz/DASH_720.mp4", "https://v.redd.it/zv89llsvexdz"),
    ],
)
def test_reddit_share_and_video_links_need_safe_resolution(parser, url, canonical):
    link = parser.parse(url)
    assert link.platform == "reddit" and link.needs_resolution
    assert link.canonical_url == canonical


@pytest.mark.parametrize(
    "url",
    [
        "https://www.reddit.com/",
        "https://www.reddit.com/r/videos/",
        "https://www.reddit.com/user/someone/",
        "https://www.reddit.com/r/videos/wiki/index",
        "https://www.reddit.com/r/videos/comments/",
        "https://i.redd.it/abc123.jpg",  # image host is not accepted at all
        "https://preview.redd.it/abc.png",
    ],
)
def test_non_post_reddit_urls_are_rejected(parser, url):
    with pytest.raises(UnsupportedUrl):
        parser.parse(url)


def test_reddit_links_are_found_in_text_shared_from_the_app(parser):
    text = (
        "Check this out! https://www.reddit.com/r/aww/s/Xy12AbCd34 \n"
        "also old.reddit.com/r/videos/comments/6rrwyj/x/ and https://redd.it/90bu6w."
    )
    links, rejected = parser.parse_message(text)
    assert [(link.platform, link.source_id) for link in links] == [
        ("reddit", None),
        ("reddit", "6rrwyj"),
        ("reddit", "90bu6w"),
    ]
    assert rejected == []


def test_reddit_lookalike_hosts_are_rejected(parser):
    for url in (
        "https://reddit.com.evil.example/r/x/comments/6rrwyj/",
        "https://evilreddit.com/r/x/comments/6rrwyj/",
        "https://user:pw@www.reddit.com/r/x/comments/6rrwyj/",
        "https://www.reddit.com:8443/r/x/comments/6rrwyj/",
        "javascript://www.reddit.com/r/x/comments/6rrwyj/",
    ):
        with pytest.raises((UnsupportedUrl, UnsafeUrl)):
            parser.parse(url)


# ---- Reddit: safe short-link resolution --------------------------------------------------


async def test_share_link_resolves_to_the_post(parser):
    fetch = scripted(
        {
            "https://www.reddit.com/r/funny/s/AbCdEf1234": (
                301,
                "https://www.reddit.com/r/funny/comments/1abcde/some_title/?share_id=x",
            )
        }
    )
    link = await parser.resolve(
        parser.parse("https://www.reddit.com/r/funny/s/AbCdEf1234"), fetch, public
    )
    assert link.canonical_url == "https://www.reddit.com/comments/1abcde/"
    assert link.source_id == "1abcde"
    assert link.original_url == "https://www.reddit.com/r/funny/s/AbCdEf1234"


async def test_v_redd_it_resolves_through_both_hops(parser):
    # The real chain, observed live: v.redd.it → /video/<id> → the post.
    fetch = scripted(
        {
            "https://v.redd.it/zv89llsvexdz": (302, "https://www.reddit.com/video/zv89llsvexdz"),
            "https://www.reddit.com/video/zv89llsvexdz": (
                301,
                "https://www.reddit.com/r/videos/comments/6rrwyj/that_small_heart_attack/",
            ),
        }
    )
    link = await parser.resolve(parser.parse("https://v.redd.it/zv89llsvexdz"), fetch, public)
    assert (link.canonical_url, link.source_id) == (CANON, "6rrwyj")
    assert len(fetch.seen) == 2  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "location",
    [
        "https://evil.example/r/videos/comments/6rrwyj/",  # off-platform
        "https://www.tiktok.com/@a/video/7301234567890123456",  # different platform
        "https://user:pw@www.reddit.com/r/videos/comments/6rrwyj/",
        "http://www.reddit.com/r/funny/s/Other12345",  # a further hop over plain HTTP
        "https://www.reddit.com:8443/r/videos/comments/6rrwyj/",
    ],
)
async def test_unsafe_reddit_redirects_are_refused(parser, location):
    fetch = scripted({"https://www.reddit.com/r/funny/s/AbCdEf1234": (302, location)})
    with pytest.raises(UnsafeUrl):
        await parser.resolve(
            parser.parse("https://www.reddit.com/r/funny/s/AbCdEf1234"), fetch, public
        )


async def test_http_post_target_is_normalised_to_https_without_fetching_it(parser):
    fetch = scripted(
        {
            "https://www.reddit.com/r/funny/s/AbCdEf1234": (
                302,
                "http://www.reddit.com/r/funny/comments/1abcde/",
            )
        }
    )
    link = await parser.resolve(
        parser.parse("https://www.reddit.com/r/funny/s/AbCdEf1234"), fetch, public
    )
    assert link.canonical_url == "https://www.reddit.com/comments/1abcde/"
    assert fetch.seen == ["https://www.reddit.com/r/funny/s/AbCdEf1234"]  # type: ignore[attr-defined]


async def test_reddit_short_link_into_the_lan_is_refused(parser):
    async def private(_host: str) -> list[str]:
        return ["192.168.1.10"]

    fetch = scripted({})
    with pytest.raises(UnsafeUrl):
        await parser.resolve(parser.parse("https://v.redd.it/zv89llsvexdz"), fetch, private)
    assert fetch.seen == []  # type: ignore[attr-defined]  # nothing was requested


async def test_reddit_redirect_loops_are_bounded(parser):
    a = "https://www.reddit.com/r/funny/s/LoopAAAA11"
    b = "https://www.reddit.com/r/funny/s/LoopBBBB22"
    fetch = scripted({a: (302, b), b: (302, a)})
    with pytest.raises(UnsafeUrl):
        await parser.resolve(parser.parse(a), fetch, public)


# ---- Reddit: download arguments & metadata ------------------------------------------------


def test_reddit_downloads_are_restricted_to_the_reddit_extractor(tmp_path):
    args = RedditAdapter(command=["ytdlp"]).build_args(
        DownloadRequest(url=CANON, workdir=tmp_path, ffmpeg_path="/opt/ffmpeg")
    )
    i = args.index("--use-extractors")
    assert args[i + 1] == "reddit"  # a link post can never send yt-dlp to another site
    assert args[-2:] == ["--", CANON]
    # Separate audio and video streams are merged into one MP4 by FFmpeg.
    assert args[args.index("-f") + 1] == "bv*+ba/b"
    assert args[args.index("--merge-output-format") + 1] == "mp4"


def test_other_platforms_keep_their_existing_arguments(tmp_path):
    from app.downloaders import TikTokAdapter

    args = TikTokAdapter(command=["ytdlp"]).build_args(
        DownloadRequest(url="https://www.tiktok.com/@a/video/1", workdir=tmp_path)
    )
    assert "--use-extractors" not in args


async def test_reddit_download_collects_metadata(tmp_path):
    adapter = RedditAdapter(command=[sys.executable, str(FAKE)], enabled=True)
    result = await adapter.download(DownloadRequest(url=CANON, workdir=tmp_path))
    assert result.source_id == "6rrwyj"  # the post ID, not the v.redd.it media ID
    assert result.creator == "Antw87"
    assert result.community == "r/videos"
    assert result.caption.startswith("That small heart attack. (full title)")
    assert "Body text of the post" in result.caption
    assert result.extra["has_audio"] is True


async def test_silent_reddit_video_is_recognised_as_silent(tmp_path):
    adapter = RedditAdapter(command=[sys.executable, str(FAKE)], enabled=True)
    result = await adapter.download(
        DownloadRequest(url="https://www.reddit.com/comments/silent1/", workdir=tmp_path)
    )
    assert result.extra["has_audio"] is False


@pytest.mark.parametrize(
    ("post", "code", "phrase"),
    [
        ("txtonly", ErrorCode.NO_VIDEO, "Reddit-hosted video"),
        ("extlink", ErrorCode.NO_VIDEO, "share that link instead"),
        ("imgpost", ErrorCode.NO_VIDEO, "Reddit-hosted video"),
        ("loginreq", ErrorCode.LOGIN_REQUIRED, "Reddit asked for a login"),
        ("privsub", ErrorCode.PRIVATE, "private"),
        ("procvid", ErrorCode.NO_VIDEO, "still processing"),
        ("goneaa", ErrorCode.NOT_FOUND, "deleted"),
    ],
)
async def test_reddit_failures_are_explained(tmp_path, post, code, phrase):
    adapter = RedditAdapter(command=[sys.executable, str(FAKE)], enabled=True)
    with pytest.raises(DownloadError) as err:
        await adapter.download(
            DownloadRequest(url=f"https://www.reddit.com/comments/{post}/", workdir=tmp_path)
        )
    assert err.value.code == code
    assert phrase in err.value.message


async def test_missing_ffmpeg_is_blamed_only_when_merging_was_impossible(tmp_path, monkeypatch):
    adapter = RedditAdapter(command=[sys.executable, str(FAKE)], enabled=True)
    url = "https://www.reddit.com/comments/noffmp/"
    monkeypatch.setattr(RedditAdapter, "can_merge", staticmethod(lambda request: False))
    with pytest.raises(DownloadError) as err:
        await adapter.download(DownloadRequest(url=url, workdir=tmp_path / "a"))
    assert "FFmpeg" in err.value.message
    monkeypatch.setattr(RedditAdapter, "can_merge", staticmethod(lambda request: True))
    with pytest.raises(DownloadError) as err:
        await adapter.download(DownloadRequest(url=url, workdir=tmp_path / "b"))
    assert "FFmpeg" not in err.value.message


@requires_ffmpeg
def test_real_ytdlp_merges_separate_reddit_style_audio_and_video(tmp_path):
    """Real yt-dlp + real FFmpeg on local files: a video-only and an audio-only stream (the
    way Reddit serves them) come out as one MP4 with both tracks — no network involved."""
    video = make_video(tmp_path / "v.mp4", seconds=1, acodec=None)
    audio = tmp_path / "a.m4a"
    subprocess.run(
        [FFMPEG, "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=duration=1",
         "-c:a", "aac", str(audio)],
        check=True,
        timeout=60,
    )  # fmt: skip
    info = {
        "id": "zv89llsvexdz",
        "title": "t",
        "extractor": "Reddit",
        "extractor_key": "Reddit",
        "webpage_url": CANON,
        "formats": [
            {"format_id": "dash-v", "url": video.as_uri(), "ext": "mp4", "vcodec": "avc1",
             "acodec": "none", "height": 568, "protocol": "file"},
            {"format_id": "dash-a", "url": audio.as_uri(), "ext": "m4a", "vcodec": "none",
             "acodec": "mp4a.40.2", "protocol": "file"},
        ],
    }  # fmt: skip
    info_path = tmp_path / "info.json"
    info_path.write_text(json.dumps(info))
    out = tmp_path / "out"
    out.mkdir()
    subprocess.run(
        [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-cache-dir",
         "--enable-file-urls", "--load-info-json", str(info_path),
         *build_format_args("original", can_merge=True),
         "--ffmpeg-location", str(Path(FFMPEG).parent), "-o", str(out / "media.%(ext)s")],
        check=True,
        timeout=120,
        capture_output=True,
    )  # fmt: skip
    merged = out / "media.mp4"
    probe = subprocess.run(
        [FFPROBE, "-v", "error", "-show_entries", "stream=codec_type", "-of", "json", str(merged)],
        check=True,
        capture_output=True,
        timeout=60,
        text=True,
    )
    kinds = sorted(s["codec_type"] for s in json.loads(probe.stdout)["streams"])
    assert kinds == ["audio", "video"]


# ---- Threads ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "user", "code"),
    [
        ("https://www.threads.net/@zuck/post/C89oeSORn81", "zuck", "C89oeSORn81"),
        ("https://threads.net/@zuck/post/C89oeSORn81/", "zuck", "C89oeSORn81"),
        (
            "https://www.threads.com/@meta/post/DDzbnVKx57R?xmt=AQGzabc&slof=1",
            "meta",
            "DDzbnVKx57R",
        ),
        ("threads.com/@meta/post/DDzbnVKx57R/media", "meta", "DDzbnVKx57R"),
        (
            "https://www.threads.com/@some.user_1/post/DDzbnVKx57R/embed",
            "some.user_1",
            "DDzbnVKx57R",
        ),
    ],
)
def test_threads_urls_normalise(parser, url, user, code):
    link = parser.parse(url)
    assert link.platform == "threads"
    assert link.canonical_url == f"https://www.threads.com/@{user}/post/{code}"
    assert link.source_id == code


def test_threads_is_never_mistaken_for_instagram(parser):
    link = parser.parse("https://www.threads.net/@instagram/post/C89oeSORn81")
    assert link.platform == "threads" and platform_name(link.platform) == "Threads"
    assert parser.parse("https://www.instagram.com/reel/C89oeSORn81/").platform == "instagram"


@pytest.mark.parametrize(
    "url",
    ["https://www.threads.com/", "https://www.threads.com/@zuck", "https://www.threads.com/search"],
)
def test_non_post_threads_urls_are_rejected(parser, url):
    with pytest.raises(UnsupportedUrl):
        parser.parse(url)


def test_threads_short_links_need_resolution(parser):
    link = parser.parse("https://www.threads.com/t/C89oeSORn81")
    assert link.platform == "threads" and link.needs_resolution


async def test_threads_short_link_to_another_site_is_refused(parser):
    fetch = scripted({"https://www.threads.com/t/C89oeSORn81": (302, "https://evil.example/x")})
    with pytest.raises(UnsafeUrl):
        await parser.resolve(parser.parse("https://www.threads.com/t/C89oeSORn81"), fetch, public)


def test_threads_reports_honestly_that_it_is_unavailable():
    adapter = ThreadsAdapter(extractors=())
    reason = adapter.unavailable_reason()
    assert reason and "can't be collected yet" in reason


async def test_threads_download_refuses_without_running_anything(tmp_path):
    adapter = ThreadsAdapter(command=["definitely-not-a-binary"], extractors=())
    with pytest.raises(DownloadError) as err:
        await adapter.download(
            DownloadRequest(url="https://www.threads.com/@a/post/C89oeSORn81", workdir=tmp_path)
        )
    assert err.value.code == ErrorCode.UNSUPPORTED  # no fake success, no subprocess


def test_threads_uses_a_future_ytdlp_extractor_when_one_exists(tmp_path):
    adapter = ThreadsAdapter(command=["ytdlp"], extractors=("threads",))
    assert adapter.unavailable_reason() is None
    args = adapter.build_args(
        DownloadRequest(url="https://www.threads.com/@a/post/C89oeSORn81", workdir=tmp_path)
    )
    assert args[args.index("--use-extractors") + 1] == "threads"


def test_pinned_ytdlp_really_has_no_threads_extractor():
    """Guards the documentation: if this starts failing, yt-dlp gained Threads support and
    docs/PLATFORMS.md should be updated (collection then works automatically)."""
    from app.downloaders.threads import ytdlp_threads_extractors

    assert ytdlp_threads_extractors() == ()


# ---- shared platform behaviour ---------------------------------------------------------------


def test_five_platforms_are_registered_with_names():
    keys = {a.platform for a in default_adapters()}
    assert keys == {"tiktok", "instagram", "x", "reddit", "threads"}
    assert set(PLATFORM_NAMES) == keys


def test_creator_handles_follow_platform_conventions():
    assert creator_handle("reddit", "Antw87") == "u/Antw87"
    assert creator_handle("tiktok", "nova") == "@nova"
    assert creator_handle("threads", "zuck") == "@zuck"
    assert creator_handle("x", None) is None


def test_caption_variables_include_reddit_community():
    ctx = CaptionContext("Antw87", "reddit", CANON, "Title", "r/videos")
    text = render_template("{original_caption}\n\nvia {creator} in {community} on {platform}", ctx)
    assert text == "Title\n\nvia u/Antw87 in r/videos on Reddit"
    # Other platforms simply have no community.
    tiktok = CaptionContext("nova", "tiktok", "u", "Hi")
    assert render_template("{creator}{community}", tiktok) == "@nova"
