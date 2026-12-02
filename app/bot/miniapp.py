"""Telegram-side Mini App integration: launch buttons, the menu button and interface mode.

Everything here degrades gracefully: when the Mini App is disabled or has no public HTTPS
URL, no web_app button is ever shown and the classic bot behaves exactly as in V1.
"""

from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    MenuButtonDefault,
    MenuButtonWebApp,
    WebAppInfo,
)

from app.context import AppContext

log = logging.getLogger(__name__)

MENU_TEXT = "RepostKit"


def mini_app_url(app: AppContext) -> str | None:
    return app.config.mini_app_url


def miniapp_mode(app: AppContext) -> bool:
    """True when the owner chose the Mini App *and* it can actually be opened."""
    return app.settings.current.interface_mode == "miniapp" and mini_app_url(app) is not None


def launch_url(app: AppContext, media_id: int | None = None, screen: str | None = None) -> str:
    """Mini App URL, optionally deep-linking to a screen (query string, not the hash:
    Telegram uses the URL fragment for its own launch parameters)."""
    url = mini_app_url(app)
    assert url is not None
    if media_id is not None:
        return f"{url}?open=media-{int(media_id)}"
    if screen in ("library", "queue", "activity", "settings"):
        return f"{url}?open={screen}"
    return url


def open_button(
    app: AppContext, text: str = "📱 Open RepostKit", **target: object
) -> InlineKeyboardButton | None:
    if mini_app_url(app) is None:
        return None
    return InlineKeyboardButton(text=text, web_app=WebAppInfo(url=launch_url(app, **target)))  # type: ignore[arg-type]


def add_open_row(
    app: AppContext, kb: InlineKeyboardMarkup, text: str = "📱 Open in App", **target: object
) -> InlineKeyboardMarkup:
    """Append an 'open in the Mini App' row to an existing keyboard (no-op if unavailable)."""
    button = open_button(app, text, **target)
    if button is None:
        return kb
    return InlineKeyboardMarkup(inline_keyboard=[*kb.inline_keyboard, [button]])


async def apply_menu_button(bot: Bot, app: AppContext) -> bool:
    """Point each owner's chat menu button at the Mini App (Mini App mode) or the default.

    Returns True if Telegram accepted the change for at least one owner. A failure (e.g.
    the owner never started the bot) is logged and otherwise ignored.
    """
    url = mini_app_url(app)
    use_app = miniapp_mode(app)
    ok = False
    for chat_id in app.config.owner_ids:
        try:
            if use_app and url:
                await bot.set_chat_menu_button(
                    chat_id=chat_id,
                    menu_button=MenuButtonWebApp(text=MENU_TEXT, web_app=WebAppInfo(url=url)),
                )
            else:
                await bot.set_chat_menu_button(chat_id=chat_id, menu_button=MenuButtonDefault())
            ok = True
        except TelegramAPIError as exc:
            log.info("Could not configure the menu button for chat %s: %s", chat_id, exc)
    return ok
