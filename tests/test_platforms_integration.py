"""V2.2: Reddit and Threads inside the shared pipeline, the Mini App API and the classic bot.

Offline: yt-dlp is replaced by the scripted stand-in and Telegram by the recording session.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from app.database import JobStatus
from app.downloaders import ErrorCode, LinkParser, RedditAdapter, ThreadsAdapter
from app.services.downloads import DownloadService, PipelineConfig
from app.utils.redact import redact
from tests.conftest import requires_ffmpeg
from tests.test_bot import env as bot_env  # noqa: F401  (fixture)
from tests.test_bot import texts
from tests.test_web import Env
from tests.test_web import env as env  # fixture re-export

FAKE = Path(__file__).with_name("fake_ytdlp.py")
REDDIT = "https://www.reddit.com/r/videos/comments/6rrwyj/that_small_heart_attack/"
THREADS = "https://www.threads.net/@zuck/post/C89oeSORn81"


# ---- download pipeline -------------------------------------------------------------------


@pytest.fixture
async def service(repos, settings, storage, captions, media_tools):
    await captions.seed_defaults()
    svc = DownloadService(
        repos=repos,
        parser=LinkParser(
            [RedditAdapter(command=[sys.executable, str(FAKE)]), ThreadsAdapter(extractors=())]
        ),
        media_tools=media_tools,
        storage=storage,
        settings=settings,
        captions=captions,
        config=PipelineConfig(),
        redactor=redact,
        retry_delays=(0, 0),
    )
    yield svc
    await svc.shutdown()


async def run(service: DownloadService, url: str):
    job = await service.submit(service.parser.parse(url), chat_id=1)
    service.start(job.id)
    await service.wait_idle()
    return await service.repos.jobs.require(job.id)


@requires_ffmpeg
async def test_reddit_video_flows_through_the_shared_pipeline(
    service, repos, tmp_path, monkeypatch
):
    from tests.conftest import make_video

    monkeypatch.setenv("REPOSTKIT_FAKE_SOURCE", str(make_video(tmp_path / "src.mp4", seconds=1)))
    job = await run(service, REDDIT)
    assert job.job_status == JobStatus.DONE, job.error_detail
    item = await repos.media.require(job.media_id)
    assert item.platform == "reddit"
    assert item.source_id == "6rrwyj"
    assert item.canonical_url == "https://www.reddit.com/comments/6rrwyj/"
    assert item.creator == "Antw87"
    assert item.community == "r/videos"
    assert item.thumbnail_path  # previews/thumbnails come from the same FFmpeg pipeline
    # The same post shared another way is recognised as a duplicate.
    again = await run(service, "https://redd.it/6rrwyj")
    assert again.job_status == JobStatus.DUPLICATE
    assert again.duplicate_of == item.id
    # Library filters and search see it.
    assert await repos.media.count(platform="reddit") == 1
    assert await repos.media.count(search="r/videos") == 1


async def test_failed_reddit_job_is_recorded_and_retryable(service, repos):
    job = await run(service, "https://www.reddit.com/comments/txtonly/")
    assert job.job_status == JobStatus.FAILED
    assert job.error_code == ErrorCode.NO_VIDEO
    assert "Reddit-hosted video" in job.error_message
    assert await service.retry(job.id)  # failed-job recovery uses the normal retry path
    await service.wait_idle()


async def test_a_resumed_threads_job_fails_cleanly(service):
    job = await run(service, THREADS)
    assert job.job_status == JobStatus.FAILED
    assert job.error_code == ErrorCode.UNSUPPORTED
    assert "can't be collected yet" in job.error_message


# ---- Mini App API ------------------------------------------------------------------------


@pytest.fixture
def no_threads(env: Env) -> Env:
    """Pin Threads to its real current state (no extractor) regardless of yt-dlp version."""
    parser = env.ctx.app.parser
    parser.adapters = [
        ThreadsAdapter(extractors=()) if a.platform == "threads" else a for a in parser.adapters
    ]
    for host in ThreadsAdapter.hosts:
        parser._by_host[host] = parser.adapter_for("threads")
    return env


async def test_bootstrap_lists_five_platforms_honestly(no_threads: Env) -> None:
    boot = await (await no_threads.get("/api/bootstrap")).json()
    by_key = {p["key"]: p for p in boot["platforms"]}
    assert list(by_key) == ["tiktok", "instagram", "x", "reddit", "threads"]
    assert by_key["reddit"]["available"] is True
    assert by_key["threads"]["available"] is False and "yet" in by_key["threads"]["note"]


async def test_inspect_detects_reddit_and_flags_threads(no_threads: Env) -> None:
    res = await no_threads.post("/api/links/inspect", {"text": f"{REDDIT} {THREADS}"})
    links = (await res.json())["links"]
    assert [(link["platform"], link["platform_name"]) for link in links] == [
        ("reddit", "Reddit"),
        ("threads", "Threads"),
    ]
    assert links[0]["unavailable"] is None
    assert "can't be collected yet" in links[1]["unavailable"]


async def test_threads_only_submission_is_refused_without_a_job(no_threads: Env) -> None:
    res = await no_threads.post("/api/jobs", {"text": THREADS})
    assert res.status == 400
    assert (await res.json())["error"]["code"] == "platform_unavailable"
    assert no_threads.started == []  # type: ignore[attr-defined]


async def test_mixed_submission_collects_reddit_and_reports_threads(no_threads: Env) -> None:
    res = await no_threads.post("/api/jobs", {"text": f"{REDDIT}\n{THREADS}"})
    assert res.status == 201
    data = await res.json()
    assert [j["platform"] for j in data["jobs"]] == ["reddit"]
    assert data["unavailable"][0]["platform"] == "threads"
    assert len(no_threads.started) == 1  # type: ignore[attr-defined]


async def test_reddit_media_in_library_filters_and_detail(env: Env) -> None:
    await env.make_media(
        platform="reddit",
        source_id="6rrwyj",
        canonical_url="https://www.reddit.com/comments/6rrwyj/",
        creator="Antw87",
        community="r/videos",
    )
    await env.make_media()  # a TikTok
    reddit = await (await env.get("/api/media?platform=reddit")).json()
    assert len(reddit["items"]) == 1
    item = reddit["items"][0]
    assert item["platform_name"] == "Reddit"
    assert item["creator_handle"] == "u/Antw87"
    assert item["community"] == "r/videos"
    threads = await (await env.get("/api/media?platform=threads")).json()
    assert threads["items"] == []
    detail = await (await env.get(f"/api/media/{item['id']}")).json()
    assert detail["source_url"] == "https://www.reddit.com/comments/6rrwyj/"


async def test_unknown_platform_filter_is_rejected(env: Env) -> None:
    res = await env.get("/api/media?platform=youtube")
    assert res.status == 422


async def test_diagnostics_cover_the_new_platforms(no_threads: Env) -> None:
    d = await (await no_threads.get("/api/diagnostics")).json()
    names = {p["name"] for p in d["platforms"]}
    assert {"Reddit", "Threads"} <= names
    threads = next(p for p in d["platforms"] if p["name"] == "Threads")
    assert threads["category"] != "operational"  # never advertised as working


# ---- classic bot -------------------------------------------------------------------------


async def test_bot_collects_reddit_links(bot_env) -> None:  # noqa: F811
    await bot_env.send(f"look at this {REDDIT}")
    assert len(bot_env.started) == 1
    job = await bot_env.app.repos.jobs.require(bot_env.started[0])
    assert job.platform == "reddit"
    assert "Reddit" in texts(bot_env.session)[-1]


async def test_bot_explains_threads_links_without_creating_a_job(bot_env) -> None:  # noqa: F811
    parser = bot_env.app.parser
    stub = ThreadsAdapter(extractors=())
    for host in ThreadsAdapter.hosts:
        parser._by_host[host] = stub
    parser.adapters = [stub if a.platform == "threads" else a for a in parser.adapters]
    await bot_env.send(THREADS)
    assert bot_env.started == []
    last = texts(bot_env.session)[-1]
    assert "Threads link recognised" in last and "collected yet" in last


async def test_bot_card_shows_reddit_handle_and_subreddit(env: Env) -> None:
    from zoneinfo import ZoneInfo

    from app.bot.cards import card_text

    item = await env.make_media(
        platform="reddit",
        source_id="6rrwyj",
        canonical_url="https://www.reddit.com/comments/6rrwyj/",
        creator="Antw87",
        community="r/videos",
    )
    text = card_text(item, tz=ZoneInfo("UTC"), upload_limit=50 * 1024 * 1024)
    assert "u/Antw87" in text
    assert "<b>Community:</b> r/videos" in text
    tiktok = card_text(await env.make_media(), tz=ZoneInfo("UTC"), upload_limit=50 * 1024 * 1024)
    assert "Community" not in tiktok
