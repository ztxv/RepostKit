"""Owner-only access control, applied to *every* update before any handler runs."""

from __future__ import annotations

import contextlib
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.exceptions import TelegramAPIError
from aiogram.types import TelegramObject, Update, User

log = logging.getLogger(__name__)

NOTICE_INTERVAL = 600  # seconds between "this bot is private" replies to the same user


class OwnerOnlyMiddleware(BaseMiddleware):
    """Drops updates from anyone not on the allowlist.

    Registered as an outer middleware on ``dp.update`` so it covers messages, edited
    messages, callback queries, inline queries and every other update type uniformly.
    """

    def __init__(self, allowed_ids: frozenset[int]) -> None:
        self.allowed_ids = frozenset(allowed_ids)
        self._noticed: dict[int, float] = {}

    def is_allowed(self, user: User | None) -> bool:
        return user is not None and not user.is_bot and user.id in self.allowed_ids

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user: User | None = data.get("event_from_user")
        if self.is_allowed(user):
            return await handler(event, data)
        await self._reject(event, user)
        return None

    async def _reject(self, event: TelegramObject, user: User | None) -> None:
        uid = user.id if user else None
        log.warning("Blocked update from unauthorised user %s", uid)
        if not isinstance(event, Update):
            return
        if event.callback_query is not None:
            with contextlib.suppress(TelegramAPIError):
                await event.callback_query.answer("⛔ Not authorised.", show_alert=True)
            return
        message = event.message
        if message is None or message.chat.type != "private" or uid is None:
            return
        now = time.monotonic()
        if now - self._noticed.get(uid, -NOTICE_INTERVAL) < NOTICE_INTERVAL:
            return
        self._noticed[uid] = now
        with contextlib.suppress(TelegramAPIError):
            await message.answer(
                "⛔ This RepostKit bot is private.\n\n"
                f"Your Telegram user ID is <code>{uid}</code>. If this is your bot, add it to "
                "<code>TELEGRAM_OWNER_ID</code> in your .env file and restart RepostKit."
            )
