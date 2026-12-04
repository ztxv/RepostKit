"""V2.3 activity management: dismiss one or all failures, clear history, remove log entries.

Clearing activity only changes job status (FAILED/DUPLICATE -> DISMISSED), hides old
entries or removes log lines. Media, captions, favourites, the queue, publications and
active jobs must survive untouched.
"""

from __future__ import annotations

import asyncio
from typing import Any

from app.database import JobStatus
from tests.test_web import Env
from tests.test_web import env as env  # fixture re-export

TIKTOK = "https://www.tiktok.com/@c/video/70000000000000000{:02d}"


async def make_job(e: Env, n: int, status: JobStatus) -> Any:
    jobs = e.ctx.app.repos.jobs
    job = await jobs.create(
        TIKTOK.format(n),
        platform="tiktok",
        canonical_url=TIKTOK.format(n),
        source_id=f"70000000000000000{n:02d}",
        chat_id=None,
    )
    if status != JobStatus.RECEIVED:
        job = await jobs.update(job.id, status=status, error_code="NOT_FOUND")
    return job


async def snapshot(e: Env) -> dict[str, Any]:
    db = e.ctx.app.repos.db
    return {
        table: await db.fetchall(f"SELECT * FROM {table} ORDER BY id")  # noqa: S608
        for table in ("media_items", "publications", "caption_presets", "hashtag_groups")
    }


async def failed_badge(e: Env) -> int:
    return (await (await e.get("/api/dashboard")).json())["counts"]["failed_jobs"]


async def seed(e: Env) -> dict[str, Any]:
    """A library with every kind of record that clearing must not touch."""
    app = e.ctx.app
    queued = await e.make_media(caption="queued caption")
    await e.post(f"/api/media/{queued.id}/action", {"action": "queue"})
    fav = await e.make_media(caption="favourite caption")
    await app.repos.media.set_saved(fav.id, True)
    published = await e.make_media()
    await app.repos.publications.create(published.id, caption="posted")
    return {
        "failed": await make_job(e, 1, JobStatus.FAILED),
        "duplicate": await make_job(e, 2, JobStatus.DUPLICATE),
        "done": await make_job(e, 3, JobStatus.DONE),
        "active": await make_job(e, 4, JobStatus.RECEIVED),
    }


async def test_dismiss_all_clears_the_unread_badge_and_nothing_else(env: Env) -> None:
    jobs = await seed(env)
    before = await snapshot(env)
    assert await failed_badge(env) == 1
    res = await env.post("/api/activity/dismiss-all")
    assert res.status == 200 and (await res.json())["dismissed"] == 2
    assert await failed_badge(env) == 0
    repos = env.ctx.app.repos
    for key, expected in (
        ("failed", JobStatus.DISMISSED),
        ("duplicate", JobStatus.DISMISSED),
        ("done", JobStatus.DONE),
        ("active", JobStatus.RECEIVED),
    ):
        assert (await repos.jobs.require(jobs[key].id)).job_status == expected, key
    assert await snapshot(env) == before
    activity = await (await env.get("/api/activity")).json()
    assert activity["failed_count"] == 0
    assert [j["id"] for j in activity["active"]] == [jobs["active"].id]
    assert [j["id"] for j in activity["recent"]] == [jobs["done"].id]
    again = await env.post("/api/activity/dismiss-all")
    assert (await again.json())["dismissed"] == 0


async def test_single_dismiss_updates_the_badge(env: Env) -> None:
    jobs = await seed(env)
    assert (await env.post(f"/api/jobs/{jobs['failed'].id}/dismiss")).status == 200
    assert await failed_badge(env) == 0
    assert (await env.post(f"/api/jobs/{jobs['active'].id}/dismiss")).status == 409


async def test_clear_history_hides_old_entries_without_deleting_anything(env: Env) -> None:
    jobs = await seed(env)
    events = env.ctx.app.repos.events
    await events.log("download", "Collected an old video", job_id=jobs["done"].id)
    await events.log("error", "Old Reddit failure", level="error")
    before = await snapshot(env)
    res = await env.post("/api/activity/clear")
    assert res.status == 200 and (await res.json())["dismissed"] == 2
    assert await failed_badge(env) == 0
    activity = await (await env.get("/api/activity")).json()
    assert activity["recent"] == [] and activity["events"] == []
    assert [j["id"] for j in activity["active"]] == [jobs["active"].id]  # active jobs stay
    assert await snapshot(env) == before  # media, captions, favourites, queue, publications
    db = env.ctx.app.repos.db
    assert await db.scalar("SELECT COUNT(*) FROM events") >= 2  # hidden, not deleted
    assert await db.scalar("SELECT COUNT(*) FROM jobs") == 4

    # Anything that happens afterwards shows up again.
    await asyncio.sleep(1.1)  # timestamps have one-second resolution
    await events.log("download", "Collected a new video")
    retried = await env.ctx.app.repos.jobs.update(jobs["active"].id, status=JobStatus.FAILED)
    activity = await (await env.get("/api/activity")).json()
    assert [e["message"] for e in activity["events"]] == ["Collected a new video"]
    assert [j["id"] for j in activity["recent"]] == [retried.id]
    assert await failed_badge(env) == 1


async def test_a_history_entry_can_be_dismissed(env: Env) -> None:
    events = env.ctx.app.repos.events
    await events.log("error", "Reddit download failed", level="error")
    await events.log("download", "Collected a video")
    listed = (await (await env.get("/api/activity")).json())["events"]
    target = next(e for e in listed if e["level"] == "error")
    res = await env.client.delete(f"/api/events/{target['id']}", headers=env.h())
    assert res.status == 200
    listed = (await (await env.get("/api/activity")).json())["events"]
    assert [e["message"] for e in listed] == ["Collected a video"]
    gone = await env.client.delete(f"/api/events/{target['id']}", headers=env.h())
    assert gone.status == 404


async def test_classic_activity_log_respects_cleared_history(env: Env) -> None:
    from app.bot import screens

    await env.ctx.app.repos.events.log("error", "Old Reddit failure", level="error")
    text, _ = await screens.activity(env.ctx.app)
    assert "Old Reddit failure" in text
    await env.post("/api/activity/clear")
    text, _ = await screens.activity(env.ctx.app)
    assert "Old Reddit failure" not in text and "No activity yet" in text


async def test_cleared_at_is_not_editable_through_settings(env: Env) -> None:
    res = await env.client.patch(
        "/api/settings", json={"activity_cleared_at": "2026-01-01T00:00:00+00:00"}, headers=env.h()
    )
    assert res.status in (400, 422)
