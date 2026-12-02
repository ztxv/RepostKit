"""Notification preferences, silent delivery, Telegram chat cleanup and the publish flow UI.

Uses the real dispatcher/handlers with a recording fake Telegram session (no network).
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.bot.callbacks import Act, ChatC, Ntf, Pub, XMore
from app.bot.cards import card_keyboard
from app.bot.tracking import MessageTracker
from app.database import MediaStatus
from app.database.models import Job, PublicationStatus
from app.services.chat_cleanup import (
    DELETED,
    GONE,
    NOT_ALLOWED,
    ChatCleanupService,
)
from app.services.settings import NOTIFICATION_EVENTS, validate_setting
from app.utils.timeutil import to_iso, utcnow
from tests.conftest import create_item
from tests.fake_instagram import FakePublisher
from tests.test_bot import OWNER, card_message, env, texts  # noqa: F401
from tests.test_publishing import ready_item

# ---- preferences -------------------------------------------------------------------------


def test_recommended_notification_defaults(settings):
    s = settings.current
    assert s.notify_download_started == "silent"
    assert s.notify_download_completed == "notify"
    assert s.notify_download_failed == "notify"
    assert s.notify_duplicate == "silent"
    assert s.notify_reminder == "notify"
    assert s.notify_publish_success == "notify"
    assert s.notify_publish_failed == "notify"
    # Cleanup is opt-in: V1.0 behaviour is unchanged until the owner enables it.
    assert s.temp_message_minutes == 0 and s.card_cleanup_hours == 0
    assert not s.delete_link_messages and not s.replace_dashboard


def test_notification_validation():
    for key, (_label, modes) in NOTIFICATION_EVENTS.items():
        for mode in modes:
            assert validate_setting(key, mode) == mode
        with pytest.raises(ValueError):
            validate_setting(key, "loud")
    with pytest.raises(ValueError):
        validate_setting("notify_download_failed", "off")  # failures can't be hidden
    with pytest.raises(ValueError):
        validate_setting("card_cleanup_hours", 72)  # beyond Telegram's 48 h window
    with pytest.raises(ValueError):
        validate_setting("temp_message_minutes", 7)


async def test_preferences_persist(repos, settings):
    from app.services.settings import AppSettings, SettingsService

    await settings.update(notify_download_completed="silent", card_cleanup_hours=6)
    reloaded = SettingsService(repos.settings, AppSettings())
    await reloaded.load()
    assert reloaded.current.notify_download_completed == "silent"
    assert reloaded.current.card_cleanup_hours == 6


async def test_corrupt_preference_falls_back_to_default(repos):
    from app.services.settings import AppSettings, SettingsService

    await repos.settings.set_many({"notify_reminder": "very-loud"})
    svc = SettingsService(repos.settings, AppSettings())
    await svc.load()
    assert svc.current.notify_reminder == "notify"


# ---- silent delivery (bot level) ---------------------------------------------------------


def _sent(session, name="SendMessage"):  # type: ignore[no-untyped-def]
    return session.calls(name)


async def test_download_started_is_silent_by_default(env):  # noqa: F811
    await env.send("https://x.com/u/status/1856000000000000001")
    status = _sent(env.session)[-1]
    assert "Link received" in status.text and status.disable_notification is True
    assert len(env.started) == 1


async def test_download_started_off_sends_nothing(env):  # noqa: F811
    await env.app.settings.update(notify_download_started="off")
    await env.send("https://x.com/u/status/1856000000000000001")
    assert _sent(env.session) == []
    assert len(env.started) == 1  # the download itself still starts


async def test_download_started_notify(env):  # noqa: F811
    await env.app.settings.update(notify_download_started="notify")
    await env.send("https://www.tiktok.com/@a/video/7301234567890123456")
    assert not _sent(env.session)[-1].disable_notification


async def _job(env, **values) -> Job:  # type: ignore[no-untyped-def]  # noqa: F811
    job = await env.app.repos.jobs.create(
        "https://x.com/u/status/1856000000000000001",
        platform="x",
        canonical_url="https://x.com/u/status/1856000000000000001",
        source_id="1856000000000000001",
        chat_id=OWNER,
    )
    return await env.app.repos.jobs.update(job.id, status_message_id=777, **values)


async def test_failed_download_notifies_with_new_message(env):  # noqa: F811
    job = await _job(env, status="FAILED", error_message="boom", error_code="NETWORK")
    await env.app.presenter.job_failed(job)
    sent = _sent(env.session)
    assert len(sent) == 1 and "Download failed" in sent[0].text
    assert sent[0].disable_notification is False
    deleted = env.session.calls("DeleteMessage")
    assert [d.message_id for d in deleted] == [777]  # the silent progress message is replaced


async def test_failed_download_silent_edits_in_place(env):  # noqa: F811
    await env.app.settings.update(notify_download_failed="silent")
    job = await _job(env, status="FAILED", error_message="boom", error_code="NETWORK")
    await env.app.presenter.job_failed(job)
    assert _sent(env.session) == []
    edits = env.session.calls("EditMessageText")
    assert len(edits) == 1 and edits[0].message_id == 777


async def test_duplicate_off_removes_progress_message(env):  # noqa: F811
    await env.app.settings.update(notify_duplicate="off")
    job = await _job(env, status="DUPLICATE")
    await env.app.presenter.job_duplicate(job, None)
    assert _sent(env.session) == [] and not env.session.calls("EditMessageText")
    assert [d.message_id for d in env.session.calls("DeleteMessage")] == [777]


async def test_completed_card_respects_preference(env):  # noqa: F811
    item = await create_item(env.app.repos)
    job = await _job(env, status="DONE")
    await env.app.settings.update(notify_download_completed="silent")
    await env.app.presenter.job_ready(job, item)
    card = _sent(env.session)[-1]
    assert "Video ready" in card.text and card.disable_notification is True


async def test_reminder_respects_preference(env):  # noqa: F811
    item = await create_item(env.app.repos)
    item = await env.app.repos.media.transition(item.id, MediaStatus.QUEUED)
    item = await env.app.repos.media.set_schedule(item.id, utcnow())
    await env.app.presenter.send_reminder(item)
    assert not _sent(env.session)[-1].disable_notification
    await env.app.settings.update(notify_reminder="silent")
    await env.app.presenter.send_reminder(item)
    assert _sent(env.session)[-1].disable_notification is True


async def test_notification_screen_cycles(env):  # noqa: F811
    await env.press(Ntf(k="dc").pack())
    assert env.app.settings.current.notify_download_completed == "silent"
    await env.press(Ntf(k="ds").pack())
    assert env.app.settings.current.notify_download_started == "notify"
    edits = texts(env.session, "EditMessageText")
    assert "Custom sound" in edits[-1] and "can't choose a sound per message" in edits[-1]


# ---- chat cleanup service ----------------------------------------------------------------


class FakeDeleter:
    def __init__(self, outcome: str = DELETED) -> None:
        self.outcome = outcome
        self.deleted: list[tuple[int, int]] = []

    async def __call__(self, chat_id: int, message_id: int) -> str:
        self.deleted.append((chat_id, message_id))
        return self.outcome


@pytest.fixture
def chat(repos, settings) -> tuple[ChatCleanupService, FakeDeleter]:
    deleter = FakeDeleter()
    svc = ChatCleanupService(repos.messages, repos.media, repos.publications, settings, deleter)
    return svc, deleter


async def _age(repos, message_id: int, hours: float) -> None:  # type: ignore[no-untyped-def]
    await repos.db.execute(
        "UPDATE chat_messages SET sent_at = ? WHERE message_id = ?",
        (to_iso(utcnow() - timedelta(hours=hours)), message_id),
    )


async def test_temp_messages_auto_delete_only_when_enabled(chat, repos, settings):
    svc, deleter = chat
    await svc.track(1, 10, "temp")
    await svc.sweep(utcnow() + timedelta(hours=1))
    assert deleter.deleted == []  # default: keep
    await settings.update(temp_message_minutes=5)
    await svc.track(1, 11, "temp")
    await svc.sweep(utcnow() + timedelta(minutes=1))
    assert deleter.deleted == []
    await svc.sweep(utcnow() + timedelta(minutes=6))
    assert deleter.deleted == [(1, 11)]


async def test_card_cleanup_keeps_media_and_pending_cards(chat, repos, storage, settings):
    svc, deleter = chat
    reviewed = await create_item(repos, source_id="1")
    reviewed = await repos.media.transition(reviewed.id, MediaStatus.QUEUED)
    pending = await create_item(repos, source_id="2")
    await svc.track(1, 20, "card", media_id=reviewed.id)
    await svc.track(1, 21, "card", media_id=pending.id)
    await _age(repos, 20, 7)
    await _age(repos, 21, 7)
    await settings.update(card_cleanup_hours=6)
    result = await svc.sweep()
    assert deleter.deleted == [(1, 20)] and result.deleted == 1
    # Deleting the Telegram card never touches the video, record or queue entry.
    fresh = await repos.media.require(reviewed.id)
    assert fresh.media_status == MediaStatus.QUEUED and fresh.queue_position == 1
    assert not fresh.files_deleted


async def test_cards_of_videos_being_published_are_kept(chat, repos, storage, settings):
    svc, deleter = chat
    item = await ready_item(repos, storage)
    await repos.publications.create(item.id, caption="x")
    await svc.track(1, 30, "card", media_id=item.id)
    await svc.track(1, 31, "pubstatus", media_id=item.id)
    await _age(repos, 30, 7)
    await settings.update(card_cleanup_hours=1)
    await svc.sweep()
    assert deleter.deleted == []
    assert [m.message_id for m in await svc.eligible(1)] == []


async def test_messages_older_than_48h_are_never_attempted(chat, repos):
    svc, deleter = chat
    await svc.track(1, 40, "bot")
    await svc.track(1, 41, "bot")
    await _age(repos, 40, 49)
    eligible = await svc.eligible(1)
    assert [m.message_id for m in eligible] == [41]
    result = await svc.cleanup_now(1)
    assert deleter.deleted == [(1, 41)] and result.deleted == 1


async def test_cleanup_now_scope(chat, repos, settings):
    svc, deleter = chat
    await svc.track(1, 50, "dashboard")
    await svc.track(1, 51, "bot")
    await svc.track(1, 52, "link", job_id=1)  # the owner's own message
    await svc.track(2, 53, "bot")  # another chat
    result = await svc.cleanup_now(1, keep=[50])
    assert deleter.deleted == [(1, 51)] and result.deleted == 1
    await settings.update(delete_link_messages=True)
    await svc.cleanup_now(1, keep=[50])
    assert (1, 52) in deleter.deleted and (2, 53) not in deleter.deleted


async def test_untracked_messages_are_never_deleted(chat):
    svc, deleter = chat
    await svc.cleanup_now(1)
    await svc.sweep()
    assert deleter.deleted == []


async def test_telegram_refusals_are_recorded_not_retried(repos, settings):
    deleter = FakeDeleter(NOT_ALLOWED)
    svc = ChatCleanupService(repos.messages, repos.media, repos.publications, settings, deleter)
    await svc.track(1, 60, "bot")
    result = await svc.cleanup_now(1)
    assert result.skipped_old == 1 and result.deleted == 0
    await svc.cleanup_now(1)
    assert deleter.deleted == [(1, 60)]  # not attempted again
    deleter.outcome = GONE
    await svc.track(1, 61, "bot")
    result = await svc.cleanup_now(1)
    assert result.deleted == 0 and await svc.eligible(1) == []


async def test_link_message_removed_only_when_opted_in(chat, repos, settings):
    svc, deleter = chat
    await svc.track(1, 70, "link", job_id=5)
    await svc.delete_link_message(1, 5)
    assert deleter.deleted == []
    await settings.update(delete_link_messages=True)
    await svc.delete_link_message(1, 5)
    assert deleter.deleted == [(1, 70)]


async def test_dashboard_replacement(chat, repos, settings):
    svc, deleter = chat
    await svc.track(1, 80, "dashboard")
    await svc.track(1, 81, "dashboard")
    await svc.previous_dashboards(1, keep=81)
    assert deleter.deleted == []
    await settings.update(replace_dashboard=True)
    await svc.previous_dashboards(1, keep=81)
    assert deleter.deleted == [(1, 80)]


async def test_tracker_middleware_records_sent_messages(env):  # noqa: F811
    env.bot.session.middleware(MessageTracker(env.app.chat))
    await env.send("/menu")
    counts = await env.app.repos.messages.counts()
    assert counts.get("dashboard") == 1
    sent = _sent(env.session)[-1]
    tracked = await env.app.repos.messages.live(chat_id=OWNER)
    assert tracked and tracked[-1].kind == "dashboard"
    await env.app.presenter.bot.delete_message(OWNER, tracked[-1].message_id)
    assert await env.app.repos.messages.live(["dashboard"]) == []
    assert sent.text


async def test_cleanup_buttons_update_settings(env):  # noqa: F811
    await env.press(ChatC(a="card").pack())
    assert env.app.settings.current.card_cleanup_hours == 1
    await env.press(ChatC(a="link").pack())
    assert env.app.settings.current.delete_link_messages is True
    await env.press(ChatC(a="ask").pack())
    assert "Clean up this chat?" in texts(env.session, "EditMessageText")[-1]


async def test_retention_settings_unchanged_by_upgrade(settings):
    s = settings.current
    assert s.retention_days == 0 and s.auto_cleanup is False


# ---- publish flow in Telegram ------------------------------------------------------------


@pytest.fixture
async def ig(env):  # noqa: F811
    fake = FakePublisher()
    env.app.publishing.client = fake
    env.app.publishing.poll_interval = 0
    env.app.publishing.retry_delay = 0
    env.app.publishing.observer = env.app.presenter
    return fake


async def test_publish_button_only_for_approved_or_queued(env, ig):  # noqa: F811
    pending = await create_item(env.app.repos, source_id="p1")
    kb = card_keyboard(pending, "v", ig=True)
    assert "Publish to Instagram" not in str(kb)
    approved = await env.app.repos.media.transition(pending.id, MediaStatus.APPROVED)
    assert "Publish to Instagram" in str(card_keyboard(approved, "v", ig=True))
    assert "Publish to Instagram" not in str(card_keyboard(approved, "v", ig=False))


async def test_publish_requires_confirmation(env, ig):  # noqa: F811
    item = await ready_item(env.app.repos, env.app.storage)
    await env.press(Pub(a="ask", id=item.id).pack(), message=card_message(item))
    confirm = texts(env.session, "EditMessageCaption")[-1]
    assert f"Publish video #{item.id} to Instagram?" in confirm
    assert "@my_creator" in confirm and "Credit: @creator #reels" in confirm
    assert await env.app.repos.publications.latest_for(item.id) is None
    assert ig.count("create") == 0  # nothing is sent to Meta before confirming

    await env.press(Pub(a="go", id=item.id).pack(), message=card_message(item))
    await env.press(Pub(a="go", id=item.id).pack(), message=card_message(item))  # double tap
    await env.app.publishing.wait_idle()
    pub = await env.app.repos.publications.latest_for(item.id)
    assert pub.pub_status == PublicationStatus.PUBLISHED
    assert len(ig.posts) == 1
    results = [t for t in texts(env.session) if "Published to Instagram" in t]
    assert len(results) == 1
    result_msg = next(
        r for r in env.session.calls("SendMessage") if "Published to Instagram" in r.text
    )
    assert not result_msg.disable_notification
    progress = [r for r in env.session.calls("SendMessage") if "Publishing video #" in r.text]
    assert progress and progress[0].disable_notification is True


async def test_uncertain_result_offers_check_not_retry(env, ig):  # noqa: F811
    from app.publishers.instagram import GraphError

    ig.publish_error = GraphError("no response", kind="network")
    item = await ready_item(env.app.repos, env.app.storage)
    await env.press(Pub(a="go", id=item.id).pack(), message=card_message(item))
    await env.app.publishing.wait_idle()
    result = next(
        r for r in env.session.calls("SendMessage") if "status uncertain" in (r.text or "")
    )
    assert "Check Status" in str(result.reply_markup) and "Retry" not in str(result.reply_markup)
    pub = await env.app.repos.publications.latest_for(item.id)
    # Manual "mark as published" and discard are blocked until it's resolved.
    await env.press(Act(a="discard_yes", id=item.id).pack(), message=card_message(item))
    assert (await env.app.repos.media.require(item.id)).media_status == MediaStatus.APPROVED
    ig.publish_error = None
    await env.press(Pub(a="check", id=pub.id).pack())
    assert "Finish publishing" in texts(env.session, "EditMessageText")[-1]
    await env.press(Pub(a="finishyes", id=pub.id).pack())
    assert (await env.app.repos.publications.require(pub.id)).pub_status == "PUBLISHED"
    assert len(ig.posts) == 1


async def test_instagram_screen_never_shows_token(env, ig):  # noqa: F811
    await env.send("/instagram")
    screen = texts(env.session)[-1]
    assert "Instagram Publishing" in screen
    assert "Tokens are never shown" in screen


async def test_instagram_screen_when_not_configured(env):  # noqa: F811
    await env.send("/instagram")
    screen = texts(env.session)[-1]
    assert "Not configured" in screen and "INSTAGRAM_ACCESS_TOKEN" in screen


async def test_collect_other_x_videos(env):  # noqa: F811
    item = await create_item(
        env.app.repos,
        platform="x",
        source_id="1856000000000000001",
        creator="poster",
        canonical_url="https://x.com/poster/status/1856000000000000001",
        original_url="https://x.com/poster/status/1856000000000000001",
        media_count=3,
    )
    kb = str(card_keyboard(item, "v"))
    assert "Video 2/3" in kb and "Video 3/3" in kb
    await env.press(XMore(id=item.id, n=2).pack(), message=card_message(item))
    job = await env.app.repos.jobs.require(env.started[-1])
    assert job.source_id == "1856000000000000001/2"
    assert job.canonical_url == "https://x.com/poster/status/1856000000000000001/video/2"


async def test_all_new_screens_render(env, ig, caplog):  # noqa: F811
    from app.bot.callbacks import Nav, Set

    for data in (
        Set(k="ntf").pack(),
        Set(k="chat").pack(),
        Set(k="ig").pack(),
        Set(k="sto").pack(),
        Nav(to="ig").pack(),
        Nav(to="diag").pack(),
        Nav(to="settings").pack(),
        Nav(to="home").pack(),
        Nav(to="help").pack(),
        Pub(a="conn").pack(),
        ChatC(a="tmp").pack(),
        ChatC(a="dash").pack(),
        ChatC(a="view").pack(),
        ChatC(a="run").pack(),
    ):
        await env.press(data)
    for command in ("/cleanup", "/instagram", "/menu", "/health", "/help", "/settings"):
        await env.send(command)
    alerts = [a for a in env.session.calls("AnswerCallbackQuery") if "wrong" in (a.text or "")]
    assert alerts == []  # no handler crashed
    assert "Unhandled error" not in caplog.text
    screens = texts(env.session, "EditMessageText") + texts(env.session)
    joined = "\n".join(screens)
    for expected in (
        "Notifications",
        "Chat Cleanup",
        "Instagram Publishing",
        "Storage",
        "Diagnostics",
        "Clean up this chat?",
        "X (Twitter) extraction",
        "permanently deleted",
    ):
        assert expected in joined, expected
