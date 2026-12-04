"""Typed callback data (each well under Telegram's 64-byte limit).

aiogram validates and type-converts these on parse; malformed or tampered data simply
fails to match any handler and is answered by the fallback "expired button" handler.
Media/job IDs are always re-loaded from the database, never trusted blindly.
"""

from __future__ import annotations

from aiogram.filters.callback_data import CallbackData

# Card contexts: where a media card is being shown (controls its navigation row).
CTX_VIEW = "v"
CTX_REVIEW = "r"
CTX_LIBRARY = "l"
CTX_QUEUE = "q"
CTX_HISTORY = "h"
CONTEXTS = {CTX_VIEW, CTX_REVIEW, CTX_LIBRARY, CTX_QUEUE, CTX_HISTORY}


class Nav(CallbackData, prefix="nav"):
    to: str


class Act(CallbackData, prefix="m"):
    """An action on one media item."""

    a: str
    id: int
    c: str = CTX_VIEW


class Rev(CallbackData, prefix="rv"):
    i: int


class Lib(CallbackData, prefix="lib"):
    p: str = "all"
    s: str = "active"
    o: str = "new"
    pg: int = 0


class QPage(CallbackData, prefix="qp"):
    pg: int = 0


class HPage(CallbackData, prefix="hp"):
    pg: int = 0


class FPage(CallbackData, prefix="fp"):
    pg: int = 0


class JobCB(CallbackData, prefix="j"):
    a: str
    id: int


class Sched(CallbackData, prefix="t"):
    o: str
    id: int
    c: str = CTX_VIEW


class Apply(CallbackData, prefix="ap"):
    k: str  # "p" preset | "h" hashtag group
    pid: int
    id: int
    c: str = CTX_VIEW


class Cap(CallbackData, prefix="cp"):
    a: str
    id: int = 0


class Set(CallbackData, prefix="s"):
    k: str


class Tz(CallbackData, prefix="tz"):
    i: int


class Stor(CallbackData, prefix="st"):
    a: str


class Pub(CallbackData, prefix="pb"):
    """Instagram publishing. ``id`` is a media id for ask/go, a publication id otherwise."""

    a: str
    id: int = 0
    c: str = CTX_VIEW


class Ntf(CallbackData, prefix="nf"):
    k: str


class ChatC(CallbackData, prefix="cc"):
    a: str


class XMore(CallbackData, prefix="xm"):
    """Collect another video (number ``n``) from the same X post as media item ``id``."""

    id: int
    n: int


class Auto(CallbackData, prefix="au"):
    """Publishing automation (V2.4). ``id`` is a media id for per-video actions; ``v`` is a
    small option value (mode index, preset code, or a confirmed time in Unix minutes)."""

    a: str
    id: int = 0
    v: int = 0
    c: str = CTX_VIEW
