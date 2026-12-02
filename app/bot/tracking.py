"""Records every message the bot sends, so optional chat cleanup knows what it may delete.

Implemented as an aiogram *request* middleware on the bot session: it sees each Bot API
call and its result, so no handler has to remember to register its messages. Recording
never affects delivery — failures are logged and ignored.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from aiogram.client.session.middlewares.base import BaseRequestMiddleware, NextRequestMiddlewareType
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.methods import DeleteMessage, TelegramMethod
from aiogram.methods.base import TelegramType
from aiogram.types import Message

from app.services.chat_cleanup import DELETED, FAILED, GONE, NOT_ALLOWED

if TYPE_CHECKING:
    from aiogram import Bot

    from app.services.chat_cleanup import ChatCleanupService

log = logging.getLogger(__name__)

SEND_METHODS = frozenset(
    {
        "SendMessage",
        "SendVideo",
        "SendDocument",
        "SendPhoto",
        "SendAnimation",
        "CopyMessage",
        "ForwardMessage",
    }
)


class MessageTracker(BaseRequestMiddleware):
    def __init__(self, chat: ChatCleanupService) -> None:
        self.chat = chat

    async def __call__(
        self,
        make_request: NextRequestMiddlewareType[TelegramType],
        bot: Bot,
        method: TelegramMethod[TelegramType],
    ) -> Any:
        result = await make_request(bot, method)
        try:
            name = type(method).__name__
            if name in SEND_METHODS and isinstance(result, Message):
                await self.chat.messages.record(result.chat.id, result.message_id)
            elif isinstance(method, DeleteMessage) and result is True:
                await self.chat.forget(int(method.chat_id), method.message_id)
        except Exception:
            log.debug("Message tracking failed", exc_info=True)
        return result


def make_deleter(bot: Bot):  # type: ignore[no-untyped-def]
    """A ``Deleter`` for ChatCleanupService that maps Telegram errors to outcomes."""

    async def delete(chat_id: int, message_id: int) -> str:
        try:
            await bot.delete_message(chat_id, message_id)
        except TelegramBadRequest as exc:
            text = str(exc).lower()
            if "not found" in text:
                return GONE
            if "can't be deleted" in text or "cannot be deleted" in text:
                return NOT_ALLOWED
            log.debug("delete_message(%s, %s) failed: %s", chat_id, message_id, exc)
            return NOT_ALLOWED
        except TelegramForbiddenError:
            return NOT_ALLOWED
        except Exception as exc:
            log.debug("delete_message(%s, %s) failed: %s", chat_id, message_id, exc)
            return FAILED
        return DELETED

    return delete
