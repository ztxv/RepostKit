"""Mocked integration tests: real dispatcher, routers and middleware; fake Telegram API."""

from __future__ import annotations

import itertools
from datetime import datetime

import pytest
from aiogram import Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, Chat, InlineKeyboardMarkup, Message, Update, User, Video

from app.bot.callbacks import Act, Auto, JobCB, Nav, Sched, Set
from app.bot.cards import card_keyboard
from app.bot.handlers import build_router
from app.bot.middleware import OwnerOnlyMiddleware
from app.bot.presenter import Presenter
from app.config import Config
from app.database import MediaStatus
from app.main import build_context
from app.services.storage import Storage
from tests.conftest import FFMPEG, create_item
from tests.mocked_bot import BOT_TOKEN, make_bot

OWNER = 42
STRANGER = 666
_ids = itertools.count(1)


@pytest.fixture
async def env(tmp_path):
    config = Config(
        _env_file=None,
        telegram_bot_token=BOT_TOKEN,
        telegram_owner_id=str(OWNER),
        tz="UTC",
        data_dir=tmp_path / "data",
        ffmpeg_path=FFMPEG,
    )
    storage = Storage(config.data_dir)
    storage.ensure_dirs()
    app = await build_context(config, storage)
    bot, session = make_bot()
    app.presenter = Presenter(bot, app)
    app.downloads.observer = app.presenter
    started: list[int] = []
    app.downloads.start = started.append  # never hit the network in these tests
    dp = Dispatcher(storage=MemoryStorage(), app=app)
    dp.update.outer_middleware(OwnerOnlyMiddleware(config.owner_ids))
    dp.include_router(build_router())

    class Env:
        pass

    e = Env()
    e.app, e.bot, e.session, e.dp, e.started = app, bot, session, dp, started

    async def send(text: str, user: int = OWNER, chat_type: str = "private") -> None:
        upd = Update(
            update_id=next(_ids),
            message=Message(
                message_id=next(_ids),
                date=datetime.now(),
                chat=Chat(id=user if chat_type == "private" else -100, type=chat_type),
                from_user=User(id=user, is_bot=False, first_name="T"),
                text=text,
            ),
        )
        await dp.feed_update(bot, upd)

    async def press(data: str, user: int = OWNER, message: Message | None = None) -> None:
        upd = Update(
            update_id=next(_ids),
            callback_query=CallbackQuery(
                id=str(next(_ids)),
                from_user=User(id=user, is_bot=False, first_name="T"),
                chat_instance="ci",
                data=data,
                message=message or text_message(),
            ),
        )
        await dp.feed_update(bot, upd)

    e.send, e.press = send, press
    yield e
    await app.repos.db.close()


def text_message(text: str = "screen") -> Message:
    return Message(
        message_id=500, date=datetime.now(), chat=Chat(id=OWNER, type="private"), text=text
    )


def card_message(item, ctx: str = "v") -> Message:
    kb: InlineKeyboardMarkup = card_keyboard(item, ctx)
    return Message(
        message_id=600,
        date=datetime.now(),
        chat=Chat(id=OWNER, type="private"),
        video=Video(file_id="F", file_unique_id="U", width=1, height=1, duration=1),
        caption="card",
        reply_markup=kb,
    )


def texts(session, method: str = "SendMessage") -> list[str]:
    return [
        getattr(r, "text", None) or getattr(r, "caption", None) or "" for r in session.calls(method)
    ]


# ---- authorisation -----------------------------------------------------------------------


async def test_unauthorised_message_is_blocked(env):
    await env.send("https://www.tiktok.com/@a/video/7301234567890123456", user=STRANGER)
    replies = texts(env.session)
    assert len(replies) == 1 and "private" in replies[0] and str(STRANGER) in replies[0]
    assert env.started == []
    assert await env.app.repos.jobs.count_by_status(["RECEIVED"]) == 0
    await env.send("/start", user=STRANGER)  # rate-limited notice
    assert len(texts(env.session)) == 1


async def test_unauthorised_group_message_gets_no_reply(env):
    await env.send("/menu", user=STRANGER, chat_type="group")
    assert env.session.requests == []


async def test_unauthorised_callback_is_rejected(env):
    item = await create_item(env.app.repos)
    await env.press(Act(a="approve", id=item.id).pack(), user=STRANGER, message=card_message(item))
    answers = env.session.calls("AnswerCallbackQuery")
    assert len(answers) == 1 and answers[0].show_alert and "Not authorised" in answers[0].text
    assert (await env.app.repos.media.require(item.id)).media_status == MediaStatus.PENDING_REVIEW
    assert not env.session.calls("EditMessageCaption")


# ---- dashboard & submission --------------------------------------------------------------


async def test_dashboard_shows_real_counts(env):
    await create_item(env.app.repos, source_id="1")
    queued = await create_item(env.app.repos, source_id="2")
    await env.app.queue.add(queued.id)
    await env.send("/start")
    text = texts(env.session)[-1]
    assert "RepostKit" in text and "Discover. Collect. Approve. Publish." in text
    assert "Pending review: 1" in text and "Queued videos: 1" in text
    assert "Failed jobs: 0" in text


async def test_link_submission_creates_job(env):
    await env.send("look https://www.tiktok.com/@a/video/7301234567890123456?_r=1 !")
    assert len(env.started) == 1
    job = await env.app.repos.jobs.require(env.started[0])
    assert job.canonical_url == "https://www.tiktok.com/@a/video/7301234567890123456"
    assert job.status_message_id is not None
    assert "Link received" in texts(env.session)[-1] and "TikTok" in texts(env.session)[-1]
    # Same link while still in flight → not queued twice.
    await env.send("https://www.tiktok.com/@a/video/7301234567890123456")
    assert len(env.started) == 1
    assert "already being processed" in texts(env.session)[-1]


async def test_unsupported_and_plain_text(env):
    await env.send("https://www.youtube.com/watch?v=abc")
    assert "Unsupported link" in texts(env.session)[-1]
    await env.send("hello")
    assert "TikTok" in texts(env.session)[-1]
    assert env.started == []


# ---- card actions ------------------------------------------------------------------------


async def test_approve_from_card(env):
    item = await create_item(env.app.repos)
    await env.press(Act(a="approve", id=item.id).pack(), message=card_message(item))
    assert (await env.app.repos.media.require(item.id)).media_status == MediaStatus.APPROVED
    edits = env.session.calls("EditMessageCaption")
    assert edits and "Approved" in edits[-1].caption


async def test_queue_then_schedule(env):
    item = await create_item(env.app.repos)
    await env.press(Act(a="queue", id=item.id).pack(), message=card_message(item))
    item = await env.app.repos.media.require(item.id)
    assert item.media_status == MediaStatus.QUEUED
    assert "Plan a posting time" in env.session.calls("EditMessageCaption")[-1].caption
    await env.press(Sched(o="t9", id=item.id).pack(), message=card_message(item))
    item = await env.app.repos.media.require(item.id)
    assert item.scheduled is not None and item.scheduled.hour == 9


async def test_discard_requires_confirmation(env):
    item = await create_item(env.app.repos)
    await env.press(Act(a="discard", id=item.id).pack(), message=card_message(item))
    assert (await env.app.repos.media.require(item.id)).media_status == MediaStatus.PENDING_REVIEW
    assert "Discard video" in env.session.calls("EditMessageCaption")[-1].caption
    await env.press(Act(a="discard_yes", id=item.id).pack(), message=card_message(item))
    assert (await env.app.repos.media.require(item.id)).media_status == MediaStatus.DISCARDED


async def test_invalid_transition_is_refused(env):
    item = await create_item(env.app.repos)
    await env.app.repos.media.transition(item.id, MediaStatus.REJECTED)
    await env.press(Act(a="pub", id=item.id).pack(), message=card_message(item))
    answer = env.session.calls("AnswerCallbackQuery")[-1]
    assert answer.show_alert and "isn't available" in answer.text
    assert (await env.app.repos.media.require(item.id)).media_status == MediaStatus.REJECTED


async def test_tampered_and_stale_callbacks(env):
    await env.press("m:approve:not-a-number:v")
    assert "expired" in env.session.calls("AnswerCallbackQuery")[-1].text
    await env.press(Act(a="approve", id=99999).pack())
    assert "no longer exists" in env.session.calls("AnswerCallbackQuery")[-1].text
    await env.press("totally-unknown")
    assert "expired" in env.session.calls("AnswerCallbackQuery")[-1].text


async def test_caption_editing_flow(env):
    item = await create_item(env.app.repos)
    await env.press(Act(a="cw", id=item.id).pack(), message=card_message(item))
    assert "Send the new caption" in texts(env.session)[-1]
    await env.send("New caption for {creator} #fun")
    item = await env.app.repos.media.require(item.id)
    assert item.caption == "New caption for @creator #fun"
    assert "Caption updated" in env.session.calls("EditMessageCaption")[-1].caption
    # Back to normal: a link now starts a download again.
    await env.send("https://www.instagram.com/reel/C1a2B3c4D5e/")
    assert len(env.started) == 1


async def test_cancel_input(env):
    item = await create_item(env.app.repos)
    await env.press(Act(a="cw", id=item.id).pack(), message=card_message(item))
    await env.send("/cancel")
    assert "Cancelled" in texts(env.session)[-1]
    await env.send("this is not a caption")
    assert (await env.app.repos.media.require(item.id)).caption == "Credit: @creator"


async def test_get_caption_sends_plain_text(env):
    item = await create_item(env.app.repos, caption="Credit: @creator <b>not html</b>")
    await env.press(Act(a="getcap", id=item.id).pack(), message=card_message(item))
    sent = env.session.calls("SendMessage")[-1]
    assert sent.text == "Credit: @creator <b>not html</b>" and sent.parse_mode is None


# ---- navigation, settings, diagnostics ---------------------------------------------------


@pytest.mark.parametrize(
    "screen",
    [
        "home",
        "queue",
        "library",
        "history",
        "captions",
        "settings",
        "help",
        "activity",
        "failed",
        "storage",
        "diag",
        "review",
    ],
)
async def test_every_navigation_target_renders(env, screen):
    await create_item(env.app.repos)
    await env.press(Nav(to=screen).pack())
    edits = env.session.calls("EditMessageText") + env.session.calls("SendMessage")
    assert edits, f"{screen} produced no output"
    answers = env.session.calls("AnswerCallbackQuery")
    assert answers and not any("Unknown" in (a.text or "") for a in answers)


async def test_settings_toggle_persists(env):
    assert env.app.settings.current.duplicate_detection is True
    await env.press(Set(k="dup").pack())
    assert env.app.settings.current.duplicate_detection is False
    stored = await env.app.repos.settings.all()
    assert stored["duplicate_detection"] is False
    assert "Duplicate detection: <b>Off</b>" in env.session.calls("EditMessageText")[-1].text


async def test_diagnostic_export_is_redacted(env):
    await env.press(JobCB(a="export", id=0).pack())
    doc = env.session.calls("SendDocument")[-1]
    content = doc.document.data.decode("utf-8")
    assert "RepostKit diagnostic report" in content
    assert BOT_TOKEN not in content and BOT_TOKEN.split(":")[1] not in content


# ---- publishing automation (V2.4) --------------------------------------------------------


async def test_automation_commands(env):
    await env.send("/automation")
    text = texts(env.session)[-1]
    assert "Manual Review" in text
    await env.send("/pause")
    assert env.app.settings.current.automation_paused is True
    assert "paused" in texts(env.session)[-1].lower()
    await env.send("/resume")
    assert env.app.settings.current.automation_paused is False
    assert "resumed" in texts(env.session)[-1].lower()


async def test_automation_cannot_be_enabled_without_instagram(env):
    await env.press(Auto(a="mode", v=1).pack())
    assert env.app.settings.current.automation_mode == "manual"
    answers = env.session.calls("AnswerCallbackQuery")
    assert answers and "isn't configured" in (answers[-1].text or "")
    # Even a forged confirmation callback can't bypass the checks.
    await env.press(Auto(a="mode_ok", v=1).pack())
    assert env.app.settings.current.automation_mode == "manual"


async def test_automation_list_and_settings_render(env):
    await env.press(Auto(a="list").pack())
    await env.press(Auto(a="miss").pack())
    assert env.app.settings.current.automation_missed_policy != "hold"
    answers = env.session.calls("AnswerCallbackQuery")
    assert not any("Unknown" in (a.text or "") for a in answers)
