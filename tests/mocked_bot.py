"""A Telegram session double: records every API call and returns plausible results."""

from __future__ import annotations

from collections.abc import AsyncGenerator
from datetime import datetime
from typing import Any

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import TelegramMethod
from aiogram.methods.base import TelegramType
from aiogram.types import Chat, Document, Message, User, Video

BOT_TOKEN = "123456789:AAEhBP0av28mDdTEST-TOKEN-abcdefghijklmnop"


class MockedSession(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.requests: list[TelegramMethod[Any]] = []
        self._next_id = 1000

    async def close(self) -> None:
        return None

    async def stream_content(self, *args: Any, **kwargs: Any) -> AsyncGenerator[bytes, None]:
        yield b""

    def calls(self, name: str) -> list[TelegramMethod[Any]]:
        return [r for r in self.requests if type(r).__name__ == name]

    async def make_request(
        self, bot: Bot, method: TelegramMethod[TelegramType], timeout: int | None = None
    ) -> TelegramType:
        self.requests.append(method)
        name = type(method).__name__
        if name == "GetMe":
            return User(
                id=123456789, is_bot=True, first_name="RepostKit", username="repostkit_test_bot"
            )  # type: ignore[return-value]
        if name in (
            "SendMessage",
            "SendVideo",
            "SendDocument",
            "EditMessageText",
            "EditMessageCaption",
            "EditMessageMedia",
        ):
            self._next_id += 1
            chat_id = int(getattr(method, "chat_id", None) or 1)
            msg_id = getattr(method, "message_id", None) or self._next_id
            kwargs: dict[str, Any] = {
                "message_id": msg_id,
                "date": datetime.now(),
                "chat": Chat(id=chat_id, type="private"),
            }
            if name in ("SendMessage", "EditMessageText"):
                kwargs["text"] = method.text  # type: ignore[attr-defined]
            if name in ("SendVideo", "EditMessageMedia", "EditMessageCaption"):
                kwargs["video"] = Video(
                    file_id=f"VIDEO{self._next_id}",
                    file_unique_id=f"U{self._next_id}",
                    width=1,
                    height=1,
                    duration=1,
                )
                kwargs["caption"] = getattr(method, "caption", None)
            if name == "SendDocument":
                kwargs["document"] = Document(
                    file_id=f"DOC{self._next_id}", file_unique_id=f"D{self._next_id}"
                )
            return Message(**kwargs).as_(bot)  # type: ignore[return-value]
        return True  # type: ignore[return-value]


def make_bot() -> tuple[Bot, MockedSession]:
    from aiogram.client.default import DefaultBotProperties

    session = MockedSession()
    bot = Bot(BOT_TOKEN, session=session, default=DefaultBotProperties(parse_mode="HTML"))
    return bot, session
