"""Small helpers shared by handlers."""

from __future__ import annotations

import contextlib

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from app.bot.callbacks import CTX_REVIEW, Act, Apply, Sched
from app.bot.presenter import is_media_message
from app.bot.screens import review_empty
from app.context import AppContext
from app.database.models import MediaItem


def msg_of(cb: CallbackQuery) -> Message | None:
    """The message a button belongs to, if it is still accessible (≤ 48 h old)."""
    return cb.message if isinstance(cb.message, Message) else None


async def show_screen(
    cb: CallbackQuery, app: AppContext, text: str, kb: InlineKeyboardMarkup | None
) -> Message:
    msg = msg_of(cb)
    if msg is None:
        return await app.presenter.bot.send_message(cb.from_user.id, text, reply_markup=kb)
    return await app.presenter.show_text(msg, text, kb)


async def safe_answer(cb: CallbackQuery, text: str | None = None, alert: bool = False) -> None:
    if text and len(text) > 190:  # Telegram rejects callback answers over 200 characters
        text = text[:189] + "…"
    with contextlib.suppress(TelegramAPIError):
        await cb.answer(text, show_alert=alert)


async def delete_quietly(bot: Bot, chat_id: int | None, message_id: int | None) -> None:
    if chat_id and message_id:
        with contextlib.suppress(TelegramAPIError):
            await bot.delete_message(chat_id, message_id)


def message_shows_item(msg: Message | None, media_id: int) -> bool:
    """True if ``msg`` is a media card whose buttons act on ``media_id``."""
    if msg is None or not is_media_message(msg) or msg.reply_markup is None:
        return False
    for row in msg.reply_markup.inline_keyboard:
        for button in row:
            data = button.callback_data
            if not data:
                continue
            for factory in (Act, Sched, Apply):
                with contextlib.suppress(Exception):
                    if factory.unpack(data).id == media_id:
                        return True
    return False


async def show_item(
    cb: CallbackQuery,
    app: AppContext,
    item: MediaItem,
    ctx: str,
    *,
    note: str | None = None,
) -> None:
    msg = msg_of(cb)
    if msg is None:
        await app.presenter.send_card(cb.from_user.id, item, ctx, note=note)
        return
    await app.presenter.show_card(
        msg, item, ctx, same_item=message_shows_item(msg, item.id), note=note
    )


async def show_review(
    cb: CallbackQuery | None,
    app: AppContext,
    index: int,
    *,
    message: Message | None = None,
    chat_id: int | None = None,
) -> str | None:
    """Show the pending video at ``index``. Returns a toast text, if any."""
    ids = await app.repos.media.pending_ids()
    msg = message or (msg_of(cb) if cb else None)
    target_chat = chat_id or (cb.from_user.id if cb else None)
    if not ids:
        text, kb = review_empty()
        if msg is not None and not is_media_message(msg):
            await app.presenter.show_text(msg, text, kb)
        else:
            await app.presenter.bot.send_message(target_chat, text, reply_markup=kb)  # type: ignore[arg-type]
        return None
    toast = None
    if index >= len(ids):
        index = len(ids) - 1
        toast = "That's the last video to review."
    index = max(index, 0)
    item = await app.repos.media.require(ids[index])
    if msg is None:
        await app.presenter.send_card(target_chat, item, CTX_REVIEW)  # type: ignore[arg-type]
    else:
        await app.presenter.show_card(
            msg, item, CTX_REVIEW, same_item=message_shows_item(msg, item.id)
        )
    return toast
