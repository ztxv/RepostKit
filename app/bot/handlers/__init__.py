"""Router assembly. Order matters: commands first, free-text link handling last."""

from __future__ import annotations

import contextlib
import logging

from aiogram import Router
from aiogram.exceptions import TelegramAPIError
from aiogram.types import CallbackQuery, ErrorEvent

from app.bot.handlers import (
    automation,
    captions,
    common,
    library,
    media,
    publish,
    settings,
    submit,
)

log = logging.getLogger(__name__)


def _fallback_router() -> Router:
    router = Router(name="fallback")

    @router.callback_query()
    async def expired(cb: CallbackQuery) -> None:
        with contextlib.suppress(TelegramAPIError):
            await cb.answer("This button has expired. Open /menu.", show_alert=False)

    return router


def build_router() -> Router:
    root = Router(name="root")
    root.include_routers(
        common.router.build(),
        media.router.build(),
        library.router.build(),
        captions.router.build(),
        settings.router.build(),
        publish.router.build(),
        automation.router.build(),
        submit.router.build(),
        _fallback_router(),
    )

    @root.errors()
    async def on_error(event: ErrorEvent) -> bool:
        log.error("Unhandled error while processing an update", exc_info=event.exception)
        cb = event.update.callback_query
        if cb is not None:
            with contextlib.suppress(TelegramAPIError):
                await cb.answer("⚠️ Something went wrong. Details are in the logs.", show_alert=True)
        return True

    return root
