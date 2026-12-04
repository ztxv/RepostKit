"""Publishing automation (V2.4): authorization, enrollment, scheduling, the worker loop,
safety rules and the Mini App API.

Everything runs against the scripted Instagram fake (tests/fake_instagram.py) with a
deterministic clock. Nothing is ever published for real.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.database import MediaStatus
from app.database.models import PublicationStatus, ScheduleStatus
from app.database.schema import SCHEMA_VERSION
from app.publishers.instagram import GraphError
from app.services.automation import (
    CATCH_UP_GAP,
    GRACE,
    AutomationError,
    AutomationService,
    display_status,
)
from app.services.settings import AppSettings
from app.utils.timeutil import _localize, parse_when, tomorrow_at, utcnow
from tests.fake_instagram import TOKEN, FakePublisher
from tests.test_publishing import make_service, ready_item

S = ScheduleStatus
P = PublicationStatus
NY = ZoneInfo("America/New_York")


class Clock:
    def __init__(self) -> None:
        # Start at real "now": publication rows are stamped with the wall clock.
        self.now = utcnow().replace(microsecond=0)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kw: float) -> datetime:
        self.now += timedelta(**kw)
        return self.now


class Notices:
    def __init__(self) -> None:
        self.scheduled: list[int] = []
        self.upcoming: list[int] = []
        self.attention: list[tuple[int, str]] = []

    async def auto_scheduled(self, sched, item) -> None:  # type: ignore[no-untyped-def]
        self.scheduled.append(sched.id)

    async def auto_upcoming(self, sched, item) -> None:  # type: ignore[no-untyped-def]
        self.upcoming.append(sched.id)

    async def auto_attention(self, sched, item, text) -> None:  # type: ignore[no-untyped-def]
        self.attention.append((sched.id, text))


@pytest.fixture
def fake() -> FakePublisher:
    return FakePublisher()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def notices() -> Notices:
    return Notices()


@pytest.fixture
def pubsvc(repos, storage, fake):  # type: ignore[no-untyped-def]
    return make_service(repos, storage, fake)


@pytest.fixture
def auto(repos, settings, pubsvc, captions, clock, notices) -> AutomationService:  # type: ignore[no-untyped-def]
    return AutomationService(
        repos=repos,
        settings=settings,
        publishing=pubsvc,
        captions=captions,
        notifier=notices,
        clock=clock,
    )


async def enable(auto: AutomationService, mode: str = "instant", **prefs) -> None:  # type: ignore[no-untyped-def]
    if prefs:
        await auto.settings.update(**prefs)
    await auto.set_mode(mode, confirmed=True)


_n = 0


async def accepted(auto: AutomationService, repos, storage, **over):  # type: ignore[no-untyped-def]
    """Simulate a link accepted now and processed: job (with the decision) + new video."""
    global _n
    _n += 1
    job = await repos.jobs.create(
        f"https://www.tiktok.com/@c/video/{_n}",
        platform="tiktok",
        canonical_url=None,
        source_id=None,
        chat_id=42,
        auto_publish=auto.enrollment_for_new_link(),
    )
    item = await ready_item(
        repos,
        storage,
        status=MediaStatus.PENDING_REVIEW,
        name=f"clip{_n}",
        source_id=f"79{_n:017d}",
        **over,
    )
    return job, item


async def settle(auto: AutomationService, now: datetime | None = None):  # type: ignore[no-untyped-def]
    """One tick, let any publication finish, then settle it."""
    result = await auto.tick(now)
    await auto.publishing.wait_idle()
    await auto.tick(now)
    return result


# ---- defaults & authorization -------------------------------------------------------------


async def test_defaults_are_manual_and_nothing_enrolls(auto, repos, storage, fake) -> None:  # type: ignore[no-untyped-def]
    s = AppSettings()
    assert s.automation_mode == "manual" and not s.automation_paused
    assert s.automation_missed_policy == "hold"
    assert auto.enrollment_for_new_link() is None
    job, item = await accepted(auto, repos, storage)
    assert job.auto_publish is None
    assert await auto.enroll(job, item) is None
    await settle(auto)
    assert fake.count("publish") == 0
    assert (await repos.media.require(item.id)).media_status == MediaStatus.PENDING_REVIEW


async def test_automatic_modes_require_explicit_confirmation(auto, settings) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(AutomationError) as err:
        await auto.set_mode("instant")
    assert err.value.code == "confirmation_required" and err.value.status == 409
    assert settings.current.automation_mode == "manual"
    await auto.set_mode("delayed", confirmed=True)
    assert settings.current.automation_mode == "delayed"
    assert settings.current.automation_enabled_at
    summary = await auto.activation_summary("delayed")
    assert summary["account_name"] is None or isinstance(summary["account_name"], str)
    assert summary["account_configured"] and "after processing" in summary["delay_label"]


async def test_cannot_enable_without_instagram(repos, settings, storage, captions, clock) -> None:  # type: ignore[no-untyped-def]
    unconfigured = make_service(repos, storage, None)
    svc = AutomationService(
        repos=repos, settings=settings, publishing=unconfigured, captions=captions, clock=clock
    )
    with pytest.raises(AutomationError) as err:
        await svc.set_mode("instant", confirmed=True)
    assert err.value.code == "instagram_not_configured"
    assert settings.current.automation_mode == "manual"


async def test_existing_library_is_never_retro_enrolled(auto, repos, storage, fake) -> None:  # type: ignore[no-untyped-def]
    old_pending = await ready_item(repos, storage, status=MediaStatus.PENDING_REVIEW, name="a")
    old_queued = await ready_item(
        repos, storage, status=MediaStatus.QUEUED, name="b", source_id="7100000000000000002"
    )
    # A link accepted while still in Manual Review that finishes after enabling.
    job_before, item_before = await accepted(auto, repos, storage)
    await enable(auto, "instant")
    assert await auto.enroll(job_before, item_before) is None
    await settle(auto)
    assert await repos.schedules.list_open() == []
    assert fake.count("publish") == 0
    for item in (old_pending, item_before):
        assert (await repos.media.require(item.id)).media_status == MediaStatus.PENDING_REVIEW
    assert (await repos.media.require(old_queued.id)).media_status == MediaStatus.QUEUED


# ---- enrollment & the publisher ----------------------------------------------------------


async def test_instant_publishes_through_the_existing_publisher(  # type: ignore[no-untyped-def]
    auto, repos, storage, fake, notices
) -> None:
    await enable(auto, "instant")
    job, item = await accepted(auto, repos, storage)
    sched = await auto.enroll(job, item)
    assert sched is not None and sched.sched_status == S.SCHEDULED and sched.origin == "instant"
    assert (await repos.media.require(item.id)).media_status == MediaStatus.QUEUED
    assert notices.scheduled == [sched.id]
    result = await settle(auto)
    assert result.started == 1
    done = await repos.schedules.require(sched.id)
    assert done.sched_status == S.PUBLISHED and done.publication_id
    pub = await repos.publications.require(done.publication_id)
    assert pub.pub_status == P.PUBLISHED and pub.origin == "auto"
    assert pub.schedule_id == sched.id and pub.permalink
    assert fake.count("publish") == 1 and len(fake.posts) == 1
    assert (await repos.media.require(item.id)).media_status == MediaStatus.MARKED_PUBLISHED
    # Further ticks never publish it again.
    await settle(auto)
    assert fake.count("publish") == 1


async def test_delay_counts_from_processing_and_changes_apply_to_future_links(  # type: ignore[no-untyped-def]
    auto, repos, storage, fake, clock, settings
) -> None:
    await enable(auto, "delayed", automation_delay_minutes=60)
    job, item = await accepted(auto, repos, storage)
    await settings.update(automation_delay_minutes=120)  # after acceptance: not retroactive
    clock.advance(minutes=10)  # processing took 10 minutes
    sched = await auto.enroll(job, item)
    assert sched.when == clock.now + timedelta(minutes=60)
    await settle(auto)
    assert fake.count("publish") == 0
    clock.advance(minutes=61)
    await settle(auto)
    assert fake.count("publish") == 1
    job2, item2 = await accepted(auto, repos, storage)
    sched2 = await auto.enroll(job2, item2)
    assert sched2.when == clock.now + timedelta(minutes=120)


async def test_delay_validation(settings) -> None:  # type: ignore[no-untyped-def]
    for bad in (0, -5, 31 * 1440):
        with pytest.raises(ValueError):
            await settings.update(automation_delay_minutes=bad)
    await settings.update(automation_delay_minutes=7)  # custom values are fine
    assert settings.current.automation_delay_minutes == 7


@pytest.mark.parametrize(
    ("mode", "expect", "source"),
    [
        ("none", "", "No caption"),
        ("attribution", "Credit:", "Attribution"),
        ("default", "Credit: @creator #reels", "Default caption"),
    ],
)
async def test_caption_behaviour_is_rendered_once(  # type: ignore[no-untyped-def]
    auto, repos, storage, mode, expect, source
) -> None:
    await enable(auto, "delayed", automation_caption=mode)
    job, item = await accepted(auto, repos, storage)
    sched = await auto.enroll(job, item)
    fresh = await repos.media.require(item.id)
    assert fresh.caption.startswith(expect) if expect else fresh.caption == ""
    assert sched.caption_source == source
    # Editable before publishing: the edit is what gets published.
    await repos.media.set_caption(item.id, "edited")
    assert (await repos.media.require(item.id)).caption == "edited"


async def test_missing_preset_falls_back_safely(auto, repos, storage) -> None:  # type: ignore[no-untyped-def]
    preset = await repos.presets.create("Promo", "New: {creator}")
    await enable(auto, "delayed", automation_caption="preset", automation_preset_id=preset.id)
    job, item = await accepted(auto, repos, storage)
    await repos.presets.delete(preset.id)
    sched = await auto.enroll(job, item)
    assert "unavailable" in (sched.caption_source or "")
    assert (await repos.media.require(item.id)).caption == item.caption


async def test_preset_caption(auto, repos, storage) -> None:  # type: ignore[no-untyped-def]
    preset = await repos.presets.create("Promo", "New from {creator}")
    await enable(auto, "delayed", automation_caption="preset", automation_preset_id=preset.id)
    job, item = await accepted(auto, repos, storage)
    sched = await auto.enroll(job, item)
    assert sched.caption_source == "Preset “Promo”"
    assert (await repos.media.require(item.id)).caption.startswith("New from")


# ---- reminders vs automatic publication --------------------------------------------------


async def test_reminders_never_publish(auto, repos, storage, fake, clock) -> None:  # type: ignore[no-untyped-def]
    await enable(auto, "instant")
    item = await ready_item(repos, storage, status=MediaStatus.QUEUED)
    await repos.media.set_schedule(item.id, clock.now - timedelta(minutes=1))
    await settle(auto)
    assert fake.count("publish") == 0
    fresh = await repos.media.require(item.id)
    assert display_status(None, fresh) == "reminder"


async def test_individual_schedule_reschedule_and_cancel(auto, repos, storage, fake, clock) -> None:  # type: ignore[no-untyped-def]
    item = await ready_item(repos, storage, status=MediaStatus.APPROVED)
    sched = await auto.schedule_individual(item.id, clock.now + timedelta(hours=1))
    assert sched.origin == "individual"
    assert (await repos.media.require(item.id)).media_status == MediaStatus.QUEUED
    # Scheduling again reschedules the same row (never a second schedule).
    moved = await auto.schedule_individual(item.id, clock.now + timedelta(hours=2))
    assert moved.id == sched.id and moved.when == clock.now + timedelta(hours=2)
    await settle(auto, clock.now + timedelta(hours=1, minutes=5))  # the old time: nothing
    assert fake.count("publish") == 0
    canceled = await auto.cancel(sched.id)
    assert canceled.sched_status == S.CANCELED
    kept = await repos.media.require(item.id)
    assert kept.media_status == MediaStatus.QUEUED and kept.caption == item.caption
    await settle(auto, clock.now + timedelta(hours=3))
    assert fake.count("publish") == 0
    with pytest.raises(AutomationError):
        await auto.schedule_individual(item.id, clock.now - timedelta(hours=1))


async def test_individual_works_in_manual_mode(auto, repos, storage, fake, clock) -> None:  # type: ignore[no-untyped-def]
    assert auto.mode == "manual"
    item = await ready_item(repos, storage, status=MediaStatus.QUEUED)
    await auto.schedule_individual(item.id, clock.now + timedelta(minutes=5))
    await settle(auto, clock.advance(minutes=6))
    assert fake.count("publish") == 1


async def test_cancel_is_refused_once_publishing_started(auto, repos, storage, clock) -> None:  # type: ignore[no-untyped-def]
    item = await ready_item(repos, storage, status=MediaStatus.QUEUED)
    sched = await auto.schedule_individual(item.id, clock.now)
    claimed = await repos.schedules.claim(sched.id, clock.now)
    assert claimed is not None
    with pytest.raises(AutomationError) as err:
        await auto.cancel(sched.id)
    assert err.value.code == "already_publishing"
    with pytest.raises(AutomationError):
        await auto.reschedule(sched.id, clock.now + timedelta(hours=1))


async def test_item_pause_and_resume(auto, repos, storage, fake, clock) -> None:  # type: ignore[no-untyped-def]
    item = await ready_item(repos, storage, status=MediaStatus.QUEUED)
    sched = await auto.schedule_individual(item.id, clock.now + timedelta(minutes=2))
    await auto.pause_item(sched.id)
    await settle(auto, clock.advance(minutes=5))
    assert fake.count("publish") == 0
    resumed = await auto.resume_item(sched.id)
    assert resumed.sched_status == S.SCHEDULED and resumed.when >= clock.now
    await settle(auto)
    assert fake.count("publish") == 1


async def test_leaving_the_queue_cancels_the_schedule(auto, repos, storage, clock) -> None:  # type: ignore[no-untyped-def]
    item = await ready_item(repos, storage, status=MediaStatus.QUEUED)
    sched = await auto.schedule_individual(item.id, clock.now + timedelta(hours=1))
    await repos.media.transition(item.id, MediaStatus.APPROVED)
    gone = await repos.schedules.require(sched.id)
    assert gone.sched_status == S.CANCELED and (gone.cancel_reason or "").startswith("left_queue")


async def test_manual_publication_supersedes_the_schedule(
    auto, repos, storage, pubsvc, clock
) -> None:  # type: ignore[no-untyped-def]
    item = await ready_item(repos, storage, status=MediaStatus.QUEUED)
    sched = await auto.schedule_individual(item.id, clock.now + timedelta(hours=1))
    await pubsvc.start(item.id, 42)
    await pubsvc.wait_idle()
    done = await repos.schedules.require(sched.id)
    assert done.sched_status == S.CANCELED and done.cancel_reason == "published_manually"


# ---- global pause, missed schedules, spacing ---------------------------------------------


async def test_global_pause_holds_everything_and_resume_reports_overdue(  # type: ignore[no-untyped-def]
    auto, repos, storage, fake, clock
) -> None:
    item = await ready_item(repos, storage, status=MediaStatus.QUEUED)
    await auto.schedule_individual(item.id, clock.now + timedelta(minutes=1))
    await auto.pause()
    assert auto.paused
    await settle(auto, clock.advance(minutes=30))
    assert fake.count("publish") == 0
    result = await auto.resume()
    assert result["overdue"] == 1 and result["policy"] == "hold"
    await settle(auto)
    assert fake.count("publish") == 0  # missed → held, not published
    (held,) = await repos.schedules.list_open()
    assert held.sched_status == S.HELD and held.hold_reason == "missed"


async def test_pause_does_not_block_manual_publishing(auto, repos, storage, pubsvc) -> None:  # type: ignore[no-untyped-def]
    await auto.pause()
    item = await ready_item(repos, storage)
    pub = await pubsvc.start(item.id, 42)
    await pubsvc.wait_idle()
    assert (await repos.publications.require(pub.id)).pub_status == P.PUBLISHED


async def test_missed_policy_cancel(auto, repos, storage, fake, clock, settings) -> None:  # type: ignore[no-untyped-def]
    await settings.update(automation_missed_policy="cancel")
    item = await ready_item(repos, storage, status=MediaStatus.QUEUED)
    sched = await auto.schedule_individual(item.id, clock.now + timedelta(minutes=1))
    await settle(auto, clock.advance(hours=2))  # RepostKit was "offline"
    assert (await repos.schedules.require(sched.id)).sched_status == S.CANCELED
    assert (await repos.media.require(item.id)).media_status == MediaStatus.QUEUED
    assert fake.count("publish") == 0


async def test_missed_policy_publish_never_bursts(
    auto, repos, storage, fake, clock, settings
) -> None:  # type: ignore[no-untyped-def]
    await settings.update(automation_missed_policy="publish")
    items = [
        await ready_item(
            repos, storage, status=MediaStatus.QUEUED, name=f"m{i}", source_id=f"78{i:017d}"
        )
        for i in range(3)
    ]
    for it in items:  # due 3 hours ago: RepostKit was offline
        await repos.schedules.create(
            it.id,
            origin="individual",
            scheduled_at=clock.now - timedelta(hours=3),
            account_id=fake.user_id,
            account_name=None,
            caption_source="Video caption",
        )
    await settle(auto)
    await settle(auto)
    assert fake.count("publish") == 1  # one, then a catch-up gap
    await settle(auto, clock.advance(seconds=CATCH_UP_GAP.total_seconds() + 60))
    assert fake.count("publish") == 2


async def test_within_grace_is_not_missed(auto, repos, storage, fake, clock) -> None:  # type: ignore[no-untyped-def]
    item = await ready_item(repos, storage, status=MediaStatus.QUEUED)
    await auto.schedule_individual(item.id, clock.now + timedelta(minutes=1))
    await settle(auto, clock.advance(seconds=(GRACE - timedelta(minutes=2)).total_seconds()))
    assert fake.count("publish") == 1


async def test_spacing_between_automatic_posts(auto, repos, storage, fake, clock) -> None:  # type: ignore[no-untyped-def]
    await enable(auto, "instant", automation_interval_minutes=60)
    job1, item1 = await accepted(auto, repos, storage)
    job2, item2 = await accepted(auto, repos, storage)
    s1 = await auto.enroll(job1, item1)
    s2 = await auto.enroll(job2, item2)
    assert s2.when - s1.when == timedelta(minutes=60)
    await settle(auto)
    assert fake.count("publish") == 1
    await settle(auto, clock.advance(minutes=30))
    assert fake.count("publish") == 1
    await settle(auto, clock.advance(minutes=31))
    assert fake.count("publish") == 2


async def test_manual_publication_counts_toward_spacing(  # type: ignore[no-untyped-def]
    auto, repos, storage, fake, pubsvc, clock, settings
) -> None:
    await settings.update(automation_interval_minutes=60)
    manual = await ready_item(repos, storage, name="man", source_id="7300000000000000001")
    await pubsvc.start(manual.id, 42)
    await pubsvc.wait_idle()
    item = await ready_item(repos, storage, status=MediaStatus.QUEUED)
    await auto.schedule_individual(item.id, clock.now + timedelta(minutes=1))
    await settle(auto, clock.advance(minutes=2))
    assert fake.count("publish") == 1  # only the manual one
    await settle(auto, clock.advance(minutes=60))
    assert fake.count("publish") == 2


async def test_no_concurrent_publication_on_one_account(auto, repos, storage, fake, clock) -> None:  # type: ignore[no-untyped-def]
    busy = await ready_item(repos, storage, name="busy", source_id="7400000000000000001")
    await repos.publications.create(busy.id, caption="x", account_id="acct")  # running, manual
    item = await ready_item(repos, storage, status=MediaStatus.QUEUED)
    await auto.schedule_individual(item.id, clock.now)
    result = await auto.tick(clock.advance(minutes=1))
    assert result.started == 0 and fake.count("publish") == 0


# ---- failures, ambiguity, recovery -------------------------------------------------------


async def test_ambiguous_outcome_is_never_retried(auto, repos, storage, fake, clock) -> None:  # type: ignore[no-untyped-def]
    fake.publish_error = GraphError("connection reset", kind="network")
    fake.publish_succeeds_despite_error = True
    item = await ready_item(repos, storage, status=MediaStatus.QUEUED)
    sched = await auto.schedule_individual(item.id, clock.now)
    await settle(auto, clock.advance(minutes=1))
    for _ in range(3):
        await settle(auto, clock.advance(minutes=30))
    assert fake.count("publish") == 1
    final = await repos.schedules.require(sched.id)
    assert final.sched_status in (S.UNCERTAIN, S.PUBLISHED)


async def test_safe_failure_retries_are_bounded(auto, repos, storage, fake, clock) -> None:  # type: ignore[no-untyped-def]
    fake.create_error = GraphError(f"timeout token={TOKEN}", kind="transient")
    item = await ready_item(repos, storage, status=MediaStatus.QUEUED)
    sched = await auto.schedule_individual(item.id, clock.now)
    await settle(auto, clock.advance(minutes=1))
    retry = await repos.schedules.require(sched.id)
    assert retry.sched_status == S.SCHEDULED and retry.attempts == 1
    assert TOKEN not in (retry.last_error or "")  # redacted
    for _ in range(6):  # retries come due 5, then 10 minutes later
        await settle(auto, clock.advance(minutes=11))
    final = await repos.schedules.require(sched.id)
    assert final.sched_status == S.FAILED and final.attempts == 3
    assert fake.count("create") == 3 and fake.count("publish") == 0


async def test_auth_failure_holds(auto, repos, storage, fake, clock, notices) -> None:  # type: ignore[no-untyped-def]
    fake.create_error = GraphError("token expired", kind="auth", code=190)
    item = await ready_item(repos, storage, status=MediaStatus.QUEUED)
    sched = await auto.schedule_individual(item.id, clock.now)
    await settle(auto, clock.advance(minutes=1))
    held = await repos.schedules.require(sched.id)
    assert held.sched_status == S.HELD and held.hold_reason == "auth"
    assert fake.count("create") == 1


async def test_restart_releases_claims_without_publishing(
    auto, repos, storage, fake, clock
) -> None:  # type: ignore[no-untyped-def]
    item = await ready_item(repos, storage, status=MediaStatus.QUEUED)
    sched = await auto.schedule_individual(item.id, clock.now)
    await repos.schedules.claim(sched.id, clock.now)
    assert await auto.recover() == 1
    assert (await repos.schedules.require(sched.id)).sched_status == S.SCHEDULED
    assert fake.count("publish") == 0


async def test_upcoming_notice_is_sent_once(auto, repos, storage, clock, notices, settings) -> None:  # type: ignore[no-untyped-def]
    await settings.update(automation_upcoming_minutes=15)
    item = await ready_item(repos, storage, status=MediaStatus.QUEUED)
    sched = await auto.schedule_individual(item.id, clock.now + timedelta(minutes=10))
    await auto.tick()
    await auto.tick(clock.advance(minutes=1))
    assert notices.upcoming == [sched.id]


# ---- retention, migration, time zones ----------------------------------------------------


async def test_scheduled_media_is_protected_from_retention(auto, repos, storage, clock) -> None:  # type: ignore[no-untyped-def]
    item = await ready_item(repos, storage, status=MediaStatus.QUEUED)
    future = datetime.now(UTC) + timedelta(days=1)
    statuses = [MediaStatus.QUEUED.value]
    assert [i.id for i in await repos.media.retention_candidates(future, statuses)] == [item.id]
    await auto.schedule_individual(item.id, clock.now + timedelta(hours=1))
    assert await repos.media.retention_candidates(future, statuses) == []
    assert not await repos.media.expire_for_retention(item.id, statuses)


async def test_schema_includes_schedules(db) -> None:  # type: ignore[no-untyped-def]
    assert SCHEMA_VERSION >= 4
    row = await db.fetchone(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'publish_schedules'"
    )
    assert row is not None
    cols = {r["name"] for r in await db.fetchall("PRAGMA table_info(publications)")}
    assert {"origin", "schedule_id", "error_kind"} <= cols


def test_dst_nonexistent_time_shifts_forward() -> None:
    # 2026-03-08 02:30 doesn't exist in New York (clocks jump 02:00 → 03:00).
    dt = _localize(datetime(2026, 3, 8).date(), datetime(2026, 3, 8, 2, 30).time(), NY)
    assert (dt.hour, dt.minute) == (3, 30)
    assert dt.astimezone(UTC) == datetime(2026, 3, 8, 7, 30, tzinfo=UTC)


def test_dst_ambiguous_time_uses_first_occurrence() -> None:
    # 2026-11-01 01:30 happens twice in New York; the first is EDT (UTC-4).
    dt = _localize(datetime(2026, 11, 1).date(), datetime(2026, 11, 1, 1, 30).time(), NY)
    assert dt.astimezone(UTC) == datetime(2026, 11, 1, 5, 30, tzinfo=UTC)


def test_dst_wall_clock_is_kept_across_the_change() -> None:
    before = datetime(2026, 3, 7, 15, 0, tzinfo=UTC)  # 10:00 EST
    nxt = tomorrow_at(NY, 9, now=before)
    assert nxt.astimezone(NY).hour == 9 and nxt == datetime(2026, 3, 8, 13, 0, tzinfo=UTC)
    parsed = parse_when("2026-11-01 18:00", NY, now=before)
    assert parsed == datetime(2026, 11, 1, 23, 0, tzinfo=UTC)  # EST after fall-back


# ---- Mini App API ------------------------------------------------------------------------

from tests.test_web import Env, env  # noqa: E402,F401  (fixture reuse)


async def test_api_mode_needs_confirmation_and_instagram(env: Env) -> None:  # noqa: F811
    res = await env.client.put("/api/automation/mode", json={"mode": "instant"}, headers=env.h())
    assert res.status == 409
    assert (await res.json())["error"]["code"] == "confirmation_required"
    res = await env.client.put(
        "/api/automation/mode", json={"mode": "instant", "confirm": True}, headers=env.h()
    )
    assert res.status == 400  # Instagram isn't configured in the test environment
    data = await (await env.get("/api/automation")).json()
    assert data["status"]["mode"] == "manual" and data["status"]["state"] == "manual"
    assert TOKEN not in str(data)


async def test_api_pause_resume_and_settings_validation(env: Env) -> None:  # noqa: F811
    res = await env.post("/api/automation/pause")
    assert res.status == 200 and (await res.json())["status"]["paused"] is True
    res = await env.post("/api/automation/resume")
    body = await res.json()
    assert body["status"]["paused"] is False and body["result"]["overdue"] == 0
    bad = await env.client.patch(
        "/api/settings", json={"automation_delay_minutes": 99_999_999}, headers=env.h()
    )
    assert bad.status in (400, 422)
    mode = await env.client.patch(
        "/api/settings", json={"automation_mode": "instant"}, headers=env.h()
    )
    assert mode.status in (400, 422)  # the mode is only changed through the confirm flow


async def test_api_individual_schedule_flow(env: Env) -> None:  # noqa: F811
    app = env.ctx.app
    app.publishing.client = FakePublisher()
    item = await env.make_media()
    await app.repos.media.transition(item.id, MediaStatus.APPROVED)
    preview = await env.post(
        f"/api/media/{item.id}/auto-schedule", {"delay_minutes": 90, "preview": True}
    )
    assert preview.status == 200, await preview.text()
    p = await preview.json()
    assert p["configured"] and p["caption"] == "hello #tag" and p["at"]
    assert await app.repos.schedules.open_for(item.id) is None  # preview changes nothing
    res = await env.post(f"/api/media/{item.id}/auto-schedule", {"at": p["at"]})
    assert res.status in (200, 201), await res.text()
    detail = await res.json()
    assert detail["auto"]["display"] == "scheduled" and detail["status"] == "QUEUED"
    queue = await (await env.get("/api/queue")).json()
    assert queue["items"][0]["auto"]["id"] == detail["auto"]["id"]
    sid = detail["auto"]["id"]
    res = await env.post(f"/api/schedules/{sid}/pause")
    assert (await res.json())["auto"]["display"] == "paused"
    res = await env.client.delete(f"/api/schedules/{sid}", headers=env.h())
    assert res.status == 200
    after = await (await env.get(f"/api/media/{item.id}")).json()
    assert after["auto"] is None or not after["auto"]["is_open"]
    assert after["status"] == "QUEUED" and after["caption"] == "hello #tag"


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/automation"),
        ("PUT", "/api/automation/mode"),
        ("POST", "/api/automation/pause"),
        ("POST", "/api/automation/resume"),
        ("POST", "/api/media/1/auto-schedule"),
        ("PUT", "/api/schedules/1"),
        ("DELETE", "/api/schedules/1"),
        ("POST", "/api/schedules/1/pause"),
        ("POST", "/api/schedules/1/resume"),
    ],
)
async def test_automation_routes_require_a_session(env: Env, method: str, path: str) -> None:  # noqa: F811
    res = await env.client.request(method, path, json={})
    assert res.status == 401
