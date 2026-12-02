"""Persistence, migrations, media lifecycle, posting queue and reminders."""

from __future__ import annotations

import asyncio
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from app.database import Database, MediaStatus, Repositories
from app.database.models import InvalidTransition, check_transition
from app.database.schema import SCHEMA_VERSION
from app.services.queue import DeliveryError, QueueService, ReminderService
from app.services.settings import AppSettings, SettingsService
from tests.conftest import create_item

# ---- persistence -------------------------------------------------------------------------


async def test_data_survives_reopen(tmp_path):
    path = tmp_path / "persist.db"
    db = await Database.open(path)
    repos = Repositories(db)
    item = await create_item(repos)
    await repos.settings.set_many({"timezone": "Europe/London"})
    await repos.presets.create("Credit", "Credit: {creator}")
    await db.close()

    db2 = await Database.open(path)
    repos2 = Repositories(db2)
    again = await repos2.media.get(item.id)
    assert again is not None and again.creator == "creator"
    assert (await repos2.settings.all())["timezone"] == "Europe/London"
    assert [p.name for p in await repos2.presets.list()] == ["Credit"]
    assert await db2.scalar("PRAGMA user_version") == SCHEMA_VERSION
    await db2.close()


async def test_migrations_are_idempotent(db):
    assert await db.migrate() == SCHEMA_VERSION
    assert await db.migrate() == SCHEMA_VERSION
    assert await db.quick_check() == "ok"


async def test_queue_invariant_enforced_by_schema(db, repos):
    item = await create_item(repos)
    with pytest.raises(sqlite3.IntegrityError):
        await db.execute("UPDATE media_items SET status = 'QUEUED' WHERE id = ?", (item.id,))


async def test_concurrent_transactions_do_not_interleave(repos):
    items = [await create_item(repos, source_id=str(i)) for i in range(10)]
    await asyncio.gather(*(repos.media.transition(i.id, MediaStatus.QUEUED) for i in items))
    positions = sorted(i.queue_position for i in await repos.media.queue())
    assert positions == list(range(1, 11))


# ---- lifecycle ---------------------------------------------------------------------------


def test_transition_rules():
    check_transition(MediaStatus.PENDING_REVIEW, MediaStatus.APPROVED)
    check_transition(MediaStatus.APPROVED, MediaStatus.QUEUED)
    check_transition(MediaStatus.QUEUED, MediaStatus.MARKED_PUBLISHED)
    check_transition(MediaStatus.REJECTED, MediaStatus.PENDING_REVIEW)
    for bad in (
        (MediaStatus.DISCARDED, MediaStatus.PENDING_REVIEW),
        (MediaStatus.DISCARDED, MediaStatus.APPROVED),
        (MediaStatus.MARKED_PUBLISHED, MediaStatus.QUEUED),
        (MediaStatus.REJECTED, MediaStatus.QUEUED),
        (MediaStatus.PENDING_REVIEW, MediaStatus.MARKED_PUBLISHED),
    ):
        with pytest.raises(InvalidTransition):
            check_transition(*bad)


async def test_full_lifecycle(repos):
    item = await create_item(repos)
    assert item.media_status == MediaStatus.PENDING_REVIEW
    item = await repos.media.transition(item.id, MediaStatus.APPROVED)
    item = await repos.media.transition(item.id, MediaStatus.QUEUED)
    assert item.queue_position == 1
    item = await repos.media.transition(item.id, MediaStatus.MARKED_PUBLISHED)
    assert item.queue_position is None and item.published_at
    item = await repos.media.transition(item.id, MediaStatus.APPROVED)  # undo
    assert item.published_at is None
    item = await repos.media.transition(item.id, MediaStatus.DISCARDED, reason="test")
    assert item.discarded_reason == "test"
    with pytest.raises(InvalidTransition):
        await repos.media.transition(item.id, MediaStatus.APPROVED)


async def test_cannot_create_item_directly_in_queue(repos):
    with pytest.raises(ValueError):
        await create_item(repos, status="QUEUED")


# ---- queue -------------------------------------------------------------------------------


@pytest.fixture
def queue_svc(repos, settings):
    return QueueService(repos.media, repos.events, settings)


async def test_queue_add_reorder_remove(repos, queue_svc):
    a, b, c = [await create_item(repos, source_id=s) for s in "abc"]
    for x in (a, b, c):
        await queue_svc.add(x.id)  # approval is implicit
    order = lambda q: [i.id for i in q]  # noqa: E731
    assert order(await repos.media.queue()) == [a.id, b.id, c.id]

    await queue_svc.move(c.id, -1)
    assert order(await repos.media.queue()) == [a.id, c.id, b.id]
    await queue_svc.move(a.id, +5)  # clamped to the end
    assert order(await repos.media.queue()) == [c.id, b.id, a.id]
    await queue_svc.move(c.id, -1)  # already first: no-op
    assert order(await repos.media.queue()) == [c.id, b.id, a.id]

    removed = await queue_svc.remove(b.id)
    assert removed.media_status == MediaStatus.APPROVED
    q = await repos.media.queue()
    assert order(q) == [c.id, a.id]
    assert [i.queue_position for i in q] == [1, 2]  # positions stay compact


async def test_mark_published_and_skip(repos, queue_svc):
    a, b = [await create_item(repos, source_id=s) for s in "ab"]
    await queue_svc.add(a.id)
    await queue_svc.add(b.id)
    await queue_svc.schedule(a.id, datetime(2030, 1, 1, tzinfo=UTC))
    skipped = await queue_svc.skip(a.id)
    assert skipped.scheduled_at is None and skipped.queue_position == 2
    published = await queue_svc.mark_published(a.id)
    assert published.media_status == MediaStatus.MARKED_PUBLISHED
    assert [i.id for i in await repos.media.queue()] == [b.id]


async def test_schedule_requires_queue(repos, queue_svc):
    item = await create_item(repos)
    with pytest.raises(ValueError):
        await queue_svc.schedule(item.id, datetime(2030, 1, 1, tzinfo=UTC))


async def test_discard_removes_from_queue(repos, queue_svc):
    a, b = [await create_item(repos, source_id=s) for s in "ab"]
    await queue_svc.add(a.id)
    await queue_svc.add(b.id)
    await repos.media.transition(a.id, MediaStatus.DISCARDED)
    q = await repos.media.queue()
    assert [(i.id, i.queue_position) for i in q] == [(b.id, 1)]


# ---- reminders ---------------------------------------------------------------------------


async def _scheduled(repos, queue_svc, when, source_id="x"):
    item = await create_item(repos, source_id=source_id)
    await queue_svc.add(item.id)
    return await queue_svc.schedule(item.id, when)


async def test_reminder_sent_once(repos, settings, queue_svc):
    now = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    item = await _scheduled(repos, queue_svc, now - timedelta(minutes=1))
    future = await _scheduled(repos, queue_svc, now + timedelta(hours=1), "y")
    sent = []

    async def sender(i):
        sent.append(i.id)

    svc = ReminderService(repos.media, repos.events, settings, sender)
    assert await svc.tick(now) == 1
    assert await svc.tick(now) == 0  # no duplicate
    assert sent == [item.id]
    assert future.id not in sent


async def test_concurrent_ticks_do_not_duplicate(repos, settings, queue_svc):
    now = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    await _scheduled(repos, queue_svc, now)
    sent = []

    async def sender(i):
        await asyncio.sleep(0.01)
        sent.append(i.id)

    svc = ReminderService(repos.media, repos.events, settings, sender)
    await asyncio.gather(svc.tick(now), svc.tick(now), svc.tick(now))
    assert len(sent) == 1


async def test_reminder_state_survives_restart(tmp_path):
    path = tmp_path / "r.db"
    now = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    sent: list[int] = []

    async def sender(i):
        sent.append(i.id)

    db = await Database.open(path)
    repos = Repositories(db)
    settings = SettingsService(repos.settings, AppSettings())
    q = QueueService(repos.media, repos.events, settings)
    await _scheduled(repos, q, now - timedelta(hours=2))  # due while the app was "offline"
    await db.close()

    for _ in range(2):  # two restarts
        db = await Database.open(path)
        repos = Repositories(db)
        settings = SettingsService(repos.settings, AppSettings())
        await settings.load()
        await ReminderService(repos.media, repos.events, settings, sender).tick(now)
        await db.close()
    assert len(sent) == 1


async def test_transient_failure_retries_permanent_does_not(repos, settings, queue_svc):
    now = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    a = await _scheduled(repos, queue_svc, now, "a")
    calls: list[int] = []

    async def flaky(i):
        calls.append(i.id)
        if len(calls) == 1:
            raise DeliveryError("network down", transient=True)

    svc = ReminderService(repos.media, repos.events, settings, flaky)
    assert await svc.tick(now) == 0
    assert await svc.tick(now) == 1
    assert calls == [a.id, a.id]

    b = await _scheduled(repos, queue_svc, now, "b")

    async def blocked(i):
        calls.append(i.id)
        raise DeliveryError("bot blocked", transient=False)

    svc = ReminderService(repos.media, repos.events, settings, blocked)
    await svc.tick(now)
    await svc.tick(now)
    assert calls.count(b.id) == 1


async def test_reminders_disabled_and_rescheduling(repos, settings, queue_svc):
    now = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    item = await _scheduled(repos, queue_svc, now)
    sent = []

    async def sender(i):
        sent.append(i.id)

    svc = ReminderService(repos.media, repos.events, settings, sender)
    await settings.update(reminders_enabled=False)
    assert await svc.tick(now) == 0
    await settings.update(reminders_enabled=True)
    assert await svc.tick(now) == 1
    # Rescheduling re-arms the reminder.
    await queue_svc.schedule(item.id, now + timedelta(hours=1))
    assert await svc.tick(now + timedelta(hours=1)) == 1
    assert sent == [item.id, item.id]


async def test_unqueued_item_gets_no_reminder(repos, settings, queue_svc):
    now = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    item = await _scheduled(repos, queue_svc, now)
    await queue_svc.remove(item.id)
    sent = []

    async def sender(i):  # pragma: no cover
        sent.append(i.id)

    assert await ReminderService(repos.media, repos.events, settings, sender).tick(now) == 0
