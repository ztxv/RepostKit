"""Declarative handler registration that can build fresh aiogram routers on demand.

aiogram routers can be attached to only one parent, so module-level ``Router`` objects
can't be reused by a second Dispatcher (tests, in-process restarts). Handlers register
on a ``Routes`` table instead, and ``build()`` creates a new Router each time.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from aiogram import Router

Handler = Callable[..., Any]


class Routes:
    def __init__(self, name: str) -> None:
        self.name = name
        self._entries: list[tuple[str, tuple[Any, ...], dict[str, Any], Handler]] = []

    def _decorator(self, kind: str) -> Callable[..., Callable[[Handler], Handler]]:
        def factory(*filters: Any, **kwargs: Any) -> Callable[[Handler], Handler]:
            def register(handler: Handler) -> Handler:
                self._entries.append((kind, filters, kwargs, handler))
                return handler

            return register

        return factory

    @property
    def message(self) -> Callable[..., Callable[[Handler], Handler]]:
        return self._decorator("message")

    @property
    def callback_query(self) -> Callable[..., Callable[[Handler], Handler]]:
        return self._decorator("callback_query")

    def build(self) -> Router:
        router = Router(name=self.name)
        for kind, filters, kwargs, handler in self._entries:
            getattr(router, kind).register(handler, *filters, **kwargs)
        return router
