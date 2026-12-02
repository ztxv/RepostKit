"""V2 interface mode on the Telegram side: launch buttons, menu button, /classic and /app.

Real dispatcher, routers and middleware; fake Telegram API (no network).
"""

from __future__ import annotations

import itertools
from datetime import datetime

import pytest
from aiogram import Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    Chat,
    InlineKeyboardMarkup,
    MenuButtonDefault,
    MenuButtonWebApp,
    Message,
    Update,
    User,
)
from pydantic import ValidationError

from app.bot.callbacks import Set
from app.bot.handlers import build_router
from app.bot.middleware import OwnerOnlyMiddleware
from app.bot.miniapp import add_open_row, apply_menu_button, launch_url, miniapp_mode
from app.bot.presenter import Presenter
from app.config import Config
from app.main import build_context
from app.services.storage import Storage
from tests.mocked_bot import BOT_TOKEN, make_bot

OWNER = 42
URL = "https://repostkit.example.com/"
_ids = itertools.count(1)


def make_config(tmp_path, **over) -> Config:
    values = {
        "_env_file": None,
        "telegram_bot_token": BOT_TOKEN,
        "telegram_owner_id": str(OWNER),
        "tz": "UTC",
        "data_dir": tmp_path / "data",
        "mini_app_enabled": True,
        "mini_app_public_url": URL,
    }
    values.update(over)
    return Config(**values)


async def make_env(config: Config):
    storage = Storage(config.data_dir)
    storage.ensure_dirs()
    app = await build_context(config, storage)
    bot, session = make_bot()
    app.presenter = Presenter(bot, app)
    app.downloads.start = lambda job_id: None
    dp = Dispatcher(storage=MemoryStorage(), app=app)
    dp.update.outer_middleware(OwnerOnlyMiddleware(config.owner_ids))
    dp.include_router(build_router())

    class Env:
        pass

    e = Env()
    e.app, e.bot, e.session, e.dp = app, bot, session, dp

    async def send(text: str) -> None:
        await dp.feed_update(
            bot,
            Update(
                update_id=next(_ids),
                message=Message(
                    message_id=next(_ids),
                    date=datetime.now(),
                    chat=Chat(id=OWNER, type="private"),
                    from_user=User(id=OWNER, is_bot=False, first_name="T"),
                    text=text,
                ),
            ),
        )

    async def press(data: str) -> None:
        await dp.feed_update(
            bot,
            Update(
                update_id=next(_ids),
                callback_query=CallbackQuery(
                    id=str(next(_ids)),
                    from_user=User(id=OWNER, is_bot=False, first_name="T"),
                    chat_instance="ci",
                    data=data,
                    message=Message(
                        message_id=500,
                        date=datetime.now(),
                        chat=Chat(id=OWNER, type="private"),
                        text="screen",
                    ),
                ),
            ),
        )

    e.send, e.press = send, press
    return e


@pytest.fixture
async def env(tmp_path):
    e = await make_env(make_config(tmp_path))
    yield e
    await e.app.repos.db.close()


@pytest.fixture
async def classic_only(tmp_path):
    e = await make_env(make_config(tmp_path, mini_app_enabled=False, mini_app_public_url=None))
    yield e
    await e.app.repos.db.close()


def web_app_urls(markup: InlineKeyboardMarkup | None) -> list[str]:
    if markup is None:
        return []
    return [b.web_app.url for row in markup.inline_keyboard for b in row if b.web_app]


# ---- configuration -----------------------------------------------------------------------


def test_mini_app_is_disabled_by_default(tmp_path):
    config = Config(_env_file=None, telegram_bot_token=BOT_TOKEN, telegram_owner_id="1")
    assert config.mini_app_enabled is False
    assert config.mini_app_url is None
    assert config.mini_app_host == "127.0.0.1"


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com/",  # Telegram requires HTTPS
        "https://user:pass@example.com/",
        "https://example.com/?a=1",
        "https://example.com/#frag",
        "javascript:alert(1)",
    ],
)
def test_public_url_must_be_plain_https(tmp_path, url):
    with pytest.raises(ValidationError):
        make_config(tmp_path, mini_app_public_url=url)


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1:8080",
        "https://localhost:8080",
        "https://192.168.1.20/",
        "http://[::1]:8080",
    ],
)
def test_local_address_gets_a_tunnel_hint(tmp_path, url):
    with pytest.raises(ValidationError, match="PUBLIC https:// address of your tunnel"):
        make_config(tmp_path, mini_app_public_url=url)


def test_public_url_is_normalised(tmp_path):
    config = make_config(tmp_path, mini_app_public_url="https://Example.COM:443/app")
    assert config.mini_app_url == "https://example.com/app/"
    assert config.mini_app_origin == "https://example.com"  # what browsers send as Origin
    other_port = make_config(tmp_path, mini_app_public_url="https://example.com:8443")
    assert other_port.mini_app_origin == "https://example.com:8443"
    assert make_config(tmp_path, mini_app_enabled=False).mini_app_url is None
    assert make_config(tmp_path, mini_app_public_url="").mini_app_public_url is None


def test_launch_urls_use_the_query_string(tmp_path):
    class App:
        config = make_config(tmp_path)

    assert launch_url(App, media_id=12) == URL + "?open=media-12"  # type: ignore[arg-type]
    assert launch_url(App, screen="queue") == URL + "?open=queue"  # type: ignore[arg-type]
    assert launch_url(App, screen="../../evil") == URL  # type: ignore[arg-type]


# ---- interface mode ----------------------------------------------------------------------


async def test_existing_installs_stay_classic(env):
    assert env.app.settings.current.interface_mode == "classic"
    assert miniapp_mode(env.app) is False
    await env.send("/menu")
    msg = env.session.calls("SendMessage")[-1]
    # Classic dashboard, plus an optional "Open Mini App" button.
    assert "RepostKit" in msg.text
    assert web_app_urls(msg.reply_markup) == [URL]


async def test_classic_install_without_mini_app_shows_no_web_app_buttons(classic_only):
    await classic_only.send("/menu")
    msg = classic_only.session.calls("SendMessage")[-1]
    assert web_app_urls(msg.reply_markup) == []
    await classic_only.send("/app")
    explain = classic_only.session.calls("SendMessage")[-1]
    assert "MINI_APP" in explain.text or "not set up" in explain.text.lower()
    # Switching to Mini App mode is refused while it can't be opened.
    await classic_only.press(Set(k="ui").pack())
    assert classic_only.app.settings.current.interface_mode == "classic"
    assert classic_only.session.calls("AnswerCallbackQuery")[-1].show_alert


async def test_switching_modes_from_the_bot_updates_the_menu_button(env):
    item = await env.app.repos.media.count()
    await env.press(Set(k="ui").pack())
    assert env.app.settings.current.interface_mode == "miniapp"
    stored = await env.app.repos.settings.all()
    assert stored["interface_mode"] == "miniapp"
    buttons = env.session.calls("SetChatMenuButton")
    assert isinstance(buttons[-1].menu_button, MenuButtonWebApp)
    assert buttons[-1].menu_button.web_app.url == URL
    # /menu now shows the compact launcher; /classic still opens the classic dashboard.
    await env.send("/menu")
    launcher = env.session.calls("SendMessage")[-1]
    assert web_app_urls(launcher.reply_markup) == [URL]
    await env.send("/classic")
    classic = env.session.calls("SendMessage")[-1]
    assert classic.text != launcher.text
    # Switching back restores the default menu button; nothing was deleted.
    await env.press(Set(k="ui").pack())
    assert env.app.settings.current.interface_mode == "classic"
    assert isinstance(env.session.calls("SetChatMenuButton")[-1].menu_button, MenuButtonDefault)
    assert await env.app.repos.media.count() == item


async def test_apply_menu_button_survives_telegram_errors(env):
    from aiogram.exceptions import TelegramBadRequest

    async def boom(*args, **kwargs):
        raise TelegramBadRequest(method=None, message="chat not found")  # type: ignore[arg-type]

    env.bot.set_chat_menu_button = boom  # type: ignore[method-assign]
    assert await apply_menu_button(env.bot, env.app) is False


async def test_open_row_only_when_configured(env, classic_only):
    kb = InlineKeyboardMarkup(inline_keyboard=[])
    assert web_app_urls(add_open_row(env.app, kb, media_id=3)) == [URL + "?open=media-3"]
    assert add_open_row(classic_only.app, kb, media_id=3) is kb
