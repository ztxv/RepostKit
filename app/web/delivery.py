"""Mini App "Save Video": native Telegram delivery as a tracked background operation.

The Mini App asks the bot to post a video into the owner's private chat, where Telegram's
own media controls (e.g. "Save to Photos" on iPhone) take over. Uploading a large video can
take longer than a tunnelled HTTP request should stay open, so each delivery runs as a
background task and the app polls its state.

Safety properties:

* one delivery per (owner, video) at a time — repeated taps join the running one;
* a short cooldown after a success, so a double tap never sends the video twice
  (the user can still explicitly send it again);
* a per-owner rate limit and a small global concurrency cap on uploads;
* the destination chat is always the authenticated owner's own user ID, chosen by the
  server — the client never supplies it.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger(__name__)

SENDING = "sending"
SENT = "sent"
FAILED = "failed"

# Duck-typed result of ``Presenter.deliver_video`` (kept import-free so tests can fake it).
DeliverFn = Callable[[], Awaitable[Any]]


@dataclass
class DeliveryState:
    media_id: int
    status: str = SENDING
    message: str = "Sending video…"
    outcome: str | None = None  # original | preview | too_large | missing | deleted | error
    as_video: bool | None = None
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    repeat: bool = False  # True when this response refers to an earlier, recent delivery
    task: asyncio.Task[None] | None = field(default=None, repr=False)

    @property
    def done(self) -> bool:
        return self.status != SENDING

    def as_dict(self) -> dict[str, Any]:
        return {
            "media_id": self.media_id,
            "status": self.status,
            "message": self.message,
            "outcome": self.outcome,
            "as_video": self.as_video,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "repeat": self.repeat,
        }


class DeliveryRateLimited(Exception):
    pass


class DeliveryManager:
    def __init__(
        self,
        *,
        cooldown: float = 20.0,
        max_per_minute: int = 12,
        max_concurrent: int = 2,
        keep_seconds: float = 3600.0,
        max_entries: int = 500,
    ) -> None:
        self.cooldown = cooldown
        self.max_per_minute = max_per_minute
        self.keep_seconds = keep_seconds
        self.max_entries = max_entries
        self._uploads = asyncio.Semaphore(max_concurrent)
        self._states: dict[tuple[int, int], DeliveryState] = {}
        self._hits: dict[int, list[float]] = {}

    def get(self, user_id: int, media_id: int) -> DeliveryState | None:
        return self._states.get((user_id, media_id))

    def start(
        self, user_id: int, media_id: int, deliver: DeliverFn, *, again: bool = False
    ) -> DeliveryState:
        """Start (or join) a delivery. Raises ``DeliveryRateLimited`` when over the limit."""
        self._prune()
        key = (user_id, media_id)
        current = self._states.get(key)
        now = time.time()
        if current is not None:
            if current.status == SENDING:
                current.repeat = True
                return current
            recent = current.finished_at is not None and now - current.finished_at < self.cooldown
            if current.status == SENT and recent and not again:
                current.repeat = True
                return current
        hits = [t for t in self._hits.get(user_id, []) if now - t < 60]
        if len(hits) >= self.max_per_minute:
            self._hits[user_id] = hits
            raise DeliveryRateLimited
        hits.append(now)
        self._hits[user_id] = hits
        state = DeliveryState(media_id=media_id)
        self._states[key] = state
        state.task = asyncio.create_task(self._run(state, deliver), name=f"deliver-{media_id}")
        return state

    async def wait(self, state: DeliveryState, timeout: float) -> DeliveryState:
        """Wait up to ``timeout`` seconds for a delivery to finish (never cancels it)."""
        if state.task is not None and not state.task.done():
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(asyncio.shield(state.task), timeout)
        return state

    async def _run(self, state: DeliveryState, deliver: DeliverFn) -> None:
        try:
            async with self._uploads:
                result = await deliver()
        except asyncio.CancelledError:
            self._finish(state, FAILED, "error", "Delivery was interrupted. Try again.")
            raise
        except Exception:
            log.exception("Delivering video #%s to Telegram failed", state.media_id)
            self._finish(state, FAILED, "error", "Telegram didn't accept the video. Try again.")
            return
        if result.sent:
            state.as_video = bool(result.as_video)
            if result.outcome == "preview":
                message = "Preview sent to Telegram — the original is too large to upload."
            elif result.as_video:
                message = "Sent to Telegram"
            else:
                message = "Sent to Telegram as a file (this format can't play inline)."
            self._finish(state, SENT, result.outcome, message)
        else:
            self._finish(state, FAILED, result.outcome, result.detail or result.status)

    @staticmethod
    def _finish(state: DeliveryState, status: str, outcome: str, message: str) -> None:
        state.status = status
        state.outcome = outcome
        state.message = message
        state.finished_at = time.time()

    def _prune(self) -> None:
        now = time.time()
        stale = [
            k
            for k, s in self._states.items()
            if s.done and s.finished_at is not None and now - s.finished_at > self.keep_seconds
        ]
        for k in stale:
            del self._states[k]
        if len(self._states) > self.max_entries:
            done = sorted(
                (k for k, s in self._states.items() if s.done),
                key=lambda k: self._states[k].finished_at or 0,
            )
            for k in done[: len(self._states) - self.max_entries]:
                del self._states[k]

    async def shutdown(self) -> None:
        tasks = [s.task for s in self._states.values() if s.task and not s.task.done()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
