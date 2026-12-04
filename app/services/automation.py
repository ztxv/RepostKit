"""Publishing automation (V2.4): optional, owner-authorized automatic Instagram publication.

What this module decides — and what it does not:

* It decides **when** an authorized video may be published. Publishing itself always goes
  through the established ``PublishingService`` (the same pipeline as a manual tap), so
  uploading, container processing, ``media_publish``, reconciliation and permalinks are
  shared, never re-implemented.
* **Manual Review** (the default) never enrolls anything. In the automatic modes, the
  decision is made once, when a link is *accepted*, and persisted on the job
  (``jobs.auto_publish``). Videos already in the library, queue entries, published videos
  and links accepted before automation was enabled are never enrolled.
* Individual videos can be scheduled for automatic publication in any mode. Reminders are a
  separate feature (``media_items.scheduled_at``) and never become authorization to publish.

Schedules live in ``publish_schedules`` (database-backed, restart-safe). A single bounded
worker loop (``run_forever``) wakes every ``interval`` seconds (or when poked) and:

1. settles schedules whose publication finished (published / failed / uncertain);
2. sends optional "publishing soon" notices (claimed atomically → at most once);
3. if automation is not paused: detects missed schedules (due for longer than ``grace``
   when first seen — RepostKit was offline, paused or unavailable) and applies the owner's
   missed-schedule policy;
4. starts **at most one** publication, and only when no other publication is running on
   the account and the minimum posting interval has elapsed. The schedule is claimed with
   an atomic compare-and-set, everything is re-checked, and the publication row is created
   in the same transaction that moves the schedule to PUBLISHING.

Precision: a due schedule normally starts within one tick (30 s) of its time, later if the
account is busy, spacing applies or RepostKit isn't running. The self-hosted process must be
running and online for anything to publish; the owner's phone does not.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import random
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

from app.database import Repositories
from app.database.models import (
    CANCELABLE_SCHEDULE_STATUSES,
    InvalidTransition,
    Job,
    MediaItem,
    MediaStatus,
    Publication,
    PublicationStatus,
    PublishSchedule,
    ScheduleStatus,
)
from app.database.repositories import NotFound, OpenPublicationExists, ScheduleExists
from app.services.captions import (
    MAX_CAPTION,
    CaptionContext,
    CaptionService,
    append_hashtags,
    render_template,
)
from app.services.publishing import AUTH_EXPIRED, PublishError, PublishingService
from app.services.settings import (
    AUTO_CAPTION_LABELS,
    AUTOMATION_MODE_LABELS,
    MISSED_POLICY_LABELS,
    SettingsService,
    duration_label,
)
from app.utils.timeutil import from_iso, to_iso, utcnow

log = logging.getLogger(__name__)

S = ScheduleStatus
P = PublicationStatus

GRACE = timedelta(minutes=15)  # due longer than this when first seen → "missed"
CATCH_UP_GAP = timedelta(minutes=5)  # minimum gap between overdue (backlog) publications
STALE_CLAIM = timedelta(minutes=2)
MAX_ATTEMPTS = 3  # publication attempts per schedule, for retry-safe failures only
RETRY_DELAYS = {"transient": timedelta(minutes=5), "rate": timedelta(minutes=60)}
UPCOMING_MIN_LEAD = timedelta(minutes=1)
ATTRIBUTION_TEMPLATE = "Credit: {creator}"
AUTO_ORIGINS = ("instant", "delayed")

HOLD_LABELS = {
    "missed": "Missed while RepostKit was offline or paused",
    "instagram_unavailable": "Instagram isn't connected",
    "auth": "Instagram access token was rejected",
    "media_invalid": "The video can't be published as it is",
    "open_publication": "Another publication of this video is unresolved",
    "retries_exhausted": "Publishing kept failing",
}

# Display statuses shared by the Mini App and the classic dashboard.
DISPLAY_LABELS = {
    "manual": "Manual review",
    "reminder": "Reminder scheduled",
    "scheduled": "Auto-Publish scheduled",
    "paused": "Paused",
    "publishing": "Publishing",
    "published": "Published",
    "failed": "Failed",
    "attention": "Needs attention",
}


class AutomationError(Exception):
    """A user-facing reason why an automation request can't be done. Nothing changed."""

    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


class AutomationNotifier(Protocol):
    async def auto_scheduled(self, sched: PublishSchedule, item: MediaItem) -> None: ...
    async def auto_upcoming(self, sched: PublishSchedule, item: MediaItem) -> None: ...
    async def auto_attention(self, sched: PublishSchedule, item: MediaItem, text: str) -> None: ...


class NullNotifier:
    async def auto_scheduled(self, sched: PublishSchedule, item: MediaItem) -> None:
        return None

    async def auto_upcoming(self, sched: PublishSchedule, item: MediaItem) -> None:
        return None

    async def auto_attention(self, sched: PublishSchedule, item: MediaItem, text: str) -> None:
        return None


def display_status(
    sched: PublishSchedule | None, item: MediaItem | None = None, paused: bool = False
) -> str:
    """One of DISPLAY_LABELS' keys for a queue card."""
    if sched is None or not sched.is_open:
        if sched is not None and sched.sched_status == S.PUBLISHED:
            return "published"
        if item is not None and item.scheduled_at and not item.reminded_at:
            return "reminder"
        return "manual"
    st = sched.sched_status
    if st == S.SCHEDULED:
        return "paused" if paused else "scheduled"
    if st == S.PAUSED:
        return "paused"
    if st in (S.CLAIMED, S.PUBLISHING):
        return "publishing"
    if st == S.FAILED:
        return "failed"
    return "attention"  # HELD, UNCERTAIN


def hold_text(sched: PublishSchedule) -> str:
    if sched.sched_status == S.UNCERTAIN:
        return "Instagram didn't confirm whether it was published — check before retrying."
    reason = (sched.hold_reason or "").split(":", 1)[0]
    return HOLD_LABELS.get(reason, sched.last_error or "Needs your attention")


@dataclass
class TickResult:
    started: int = 0
    missed: int = 0
    settled: int = 0
    notices: int = 0


class AutomationService:
    def __init__(
        self,
        *,
        repos: Repositories,
        settings: SettingsService,
        publishing: PublishingService,
        captions: CaptionService,
        notifier: AutomationNotifier | None = None,
        clock: Callable[[], datetime] = utcnow,
        interval: float = 30,
        grace: timedelta = GRACE,
        rng: random.Random | None = None,
    ) -> None:
        self.repos = repos
        self.settings = settings
        self.publishing = publishing
        self.captions = captions
        self.notifier: AutomationNotifier = notifier or NullNotifier()
        self.clock = clock
        self.interval = interval
        self.grace = grace
        self.rng = rng or random.Random()
        self._wake = asyncio.Event()
        self._tick_lock = asyncio.Lock()
        self.last_tick_at: datetime | None = None
        self.last_tick_error: str | None = None

    # ---- settings & authorization ------------------------------------------------------

    @property
    def mode(self) -> str:
        return self.settings.current.automation_mode

    @property
    def paused(self) -> bool:
        return self.settings.current.automation_paused

    async def destination(self) -> tuple[str | None, str | None, str]:
        """(account_id, account_name, connection state) of the Instagram destination."""
        status = await self.publishing.connection_status()
        client = self.publishing.client
        return (client.user_id if client else None), status.account_name, status.state

    def caption_label(self) -> str:
        s = self.settings.current
        if s.automation_caption == "preset":
            return "Preset"
        return AUTO_CAPTION_LABELS[s.automation_caption]

    async def describe_caption(self) -> str:
        s = self.settings.current
        if s.automation_caption == "preset":
            preset = (
                await self.repos.presets.get(s.automation_preset_id)
                if s.automation_preset_id
                else None
            )
            return f"Preset “{preset.name}”" if preset else "Preset (not selected)"
        return AUTO_CAPTION_LABELS[s.automation_caption]

    async def activation_summary(self, mode: str | None = None) -> dict[str, Any]:
        """Everything the owner confirms before an automatic mode is switched on."""
        s = self.settings.current
        mode = mode or s.automation_mode
        account_id, account_name, state = await self.destination()
        return {
            "mode": mode,
            "mode_label": AUTOMATION_MODE_LABELS.get(mode, mode),
            "account_name": account_name,
            "account_configured": account_id is not None,
            "connection_state": state,
            "delay_minutes": 0 if mode == "instant" else s.automation_delay_minutes,
            "delay_label": "Right after processing"
            if mode == "instant"
            else f"{duration_label(s.automation_delay_minutes)} after processing",
            "interval_label": duration_label(s.automation_interval_minutes),
            "caption_label": await self.describe_caption(),
            "missed_policy_label": MISSED_POLICY_LABELS[s.automation_missed_policy],
        }

    async def set_mode(
        self, mode: str, *, confirmed: bool = False, cancel_existing: bool = True
    ) -> dict[str, Any]:
        """Change the publishing mode. Automatic modes require explicit confirmation."""
        if mode not in AUTOMATION_MODE_LABELS:
            raise AutomationError("invalid_mode", "Unknown publishing mode.")
        current = self.mode
        canceled = 0
        if mode == "manual":
            if cancel_existing:
                canceled = await self.repos.schedules.cancel_pending(
                    "returned_to_manual", AUTO_ORIGINS
                )
            await self.settings.update(automation_mode="manual", automation_enabled_at=None)
            if current != "manual":
                await self.repos.events.log(
                    "automation",
                    "Publishing mode set to Manual Review"
                    + (
                        f" — {canceled} pending automatic publication(s) canceled"
                        if canceled
                        else " — existing schedules kept"
                        if not cancel_existing
                        else ""
                    ),
                )
            return {"mode": "manual", "canceled": canceled}
        if not confirmed:
            raise AutomationError(
                "confirmation_required",
                "Automatic publishing must be confirmed explicitly.",
                status=409,
            )
        account_id, _name, state = await self.destination()
        if account_id is None:
            raise AutomationError(
                "instagram_not_configured",
                "Instagram publishing isn't configured, so automatic publishing can't be enabled.",
            )
        if state == AUTH_EXPIRED:
            raise AutomationError(
                "instagram_auth",
                "The Instagram access token was rejected. Renew it before enabling automation.",
            )
        changes: dict[str, Any] = {"automation_mode": mode}
        if current != mode or not self.settings.current.automation_enabled_at:
            changes["automation_enabled_at"] = to_iso(self.clock())
        await self.settings.update(**changes)
        if current != mode:
            summary = await self.activation_summary(mode)
            await self.repos.events.log(
                "automation",
                f"Publishing mode set to {summary['mode_label']} "
                f"(delay: {summary['delay_label']}; caption: {summary['caption_label']}). "
                "Applies to links accepted from now on.",
            )
        return {"mode": mode, "canceled": 0}

    async def pause(self) -> None:
        if not self.paused:
            await self.settings.update(automation_paused=True)
            await self.repos.events.log(
                "automation", "Automatic publishing paused (scheduled items kept)"
            )

    async def resume(self) -> dict[str, Any]:
        overdue = await self.overdue_count()
        if self.paused:
            await self.settings.update(automation_paused=False)
            await self.repos.events.log(
                "automation",
                "Automatic publishing resumed"
                + (f" — {overdue} overdue publication(s)" if overdue else ""),
            )
        self.poke()
        return {"overdue": overdue, "policy": self.settings.current.automation_missed_policy}

    async def overdue_count(self) -> int:
        due = await self.repos.schedules.list_by_status(
            [S.SCHEDULED], due_before=self.clock() - self.grace
        )
        return sum(1 for d in due if d.due_seen_at is None)

    # ---- enrollment --------------------------------------------------------------------

    def enrollment_for_new_link(self) -> dict[str, Any] | None:
        """The automation decision for a link being accepted now (persisted on the job)."""
        s = self.settings.current
        if s.automation_mode not in AUTO_ORIGINS:
            return None
        return {
            "mode": s.automation_mode,
            "delay_minutes": 0 if s.automation_mode == "instant" else s.automation_delay_minutes,
            "caption": s.automation_caption,
            "preset_id": s.automation_preset_id,
            "accepted_at": to_iso(self.clock()),
        }

    @staticmethod
    def parse_enrollment(job: Job) -> dict[str, Any] | None:
        if not job.auto_publish:
            return None
        try:
            data = json.loads(job.auto_publish)
        except ValueError:
            return None
        if not isinstance(data, dict) or data.get("mode") not in AUTO_ORIGINS:
            return None
        return data

    async def render_caption(
        self, item: MediaItem, behaviour: str, preset_id: Any
    ) -> tuple[str, str]:
        """Render the automatic caption once. Returns (caption, description of its source).

        A missing preset falls back to the video's default caption (the one rendered by the
        regular caption defaults, which keeps creator attribution) — never to random text.
        """
        ctx = CaptionContext.from_item(item)
        if behaviour == "none":
            return "", "No caption"
        if behaviour == "attribution":
            return render_template(ATTRIBUTION_TEMPLATE, ctx)[:MAX_CAPTION], "Attribution"
        preset = None
        if behaviour == "preset" and isinstance(preset_id, int):
            preset = await self.repos.presets.get(preset_id)
        elif behaviour == "random":
            presets = await self.repos.presets.list()
            preset = self.rng.choice(presets) if presets else None
        if behaviour in ("preset", "random") and preset is None:
            return item.caption, "Default caption (selected preset unavailable)"
        if preset is None:
            return item.caption, "Default caption"
        caption = render_template(preset.template, ctx)
        group = await self.captions.default_hashtags()
        if group:
            caption = append_hashtags(caption, group.tags)
        return caption[:MAX_CAPTION], f"Preset “{preset.name}”"

    async def next_slot(self, earliest: datetime) -> datetime:
        """Earliest time ≥ ``earliest`` respecting the minimum posting interval."""
        minutes = self.settings.current.automation_interval_minutes
        if minutes <= 0:
            return earliest
        gap = timedelta(minutes=minutes)
        anchors = [
            from_iso(await self.repos.schedules.last_slot()),
            from_iso(await self.repos.publications.last_activity_at()),
        ]
        floor = max((a for a in anchors if a is not None), default=None)
        if floor is None:
            return earliest
        return max(earliest, floor + gap)

    async def enroll(self, job: Job, item: MediaItem) -> PublishSchedule | None:
        """Called once a job enrolled at acceptance has produced its video. Never raises."""
        spec = self.parse_enrollment(job)
        if spec is None:
            return None
        try:
            return await self._enroll(job, item, spec)
        except Exception:
            log.exception("Automatic enrollment of video #%s failed", item.id)
            await self.repos.events.log(
                "auto_error",
                f"Couldn't schedule video #{item.id} for automatic publishing; "
                "it stays available for manual review",
                level="error",
                media_id=item.id,
            )
            return None

    async def _enroll(self, job: Job, item: MediaItem, spec: dict[str, Any]) -> PublishSchedule:
        if item.media_status != MediaStatus.PENDING_REVIEW:
            raise ValueError("only newly collected videos are enrolled")
        caption, source = await self.render_caption(
            item, str(spec.get("caption") or "default"), spec.get("preset_id")
        )
        if caption != item.caption:
            item = await self.repos.media.set_caption(item.id, caption)
        await self.repos.media.transition(item.id, MediaStatus.QUEUED)
        ready = self.clock()
        delay = timedelta(minutes=int(spec.get("delay_minutes") or 0))
        requested = ready + delay
        when = await self.next_slot(requested)
        account_id, account_name, state = await self.destination()
        status, hold = S.SCHEDULED, None
        if account_id is None:
            status, hold = S.HELD, "instagram_unavailable"
        elif state == AUTH_EXPIRED:
            status, hold = S.HELD, "auth"
        sched = await self.repos.schedules.create(
            item.id,
            origin=str(spec["mode"]),
            scheduled_at=when,
            requested_at=requested,
            account_id=account_id,
            account_name=account_name,
            caption_source=source,
            job_id=job.id,
            status=status,
            hold_reason=hold,
        )
        fresh = await self.repos.media.require(item.id)
        if status == S.HELD:
            await self._log_hold(sched, fresh)
            await self._attention(sched, fresh)
        else:
            await self.repos.events.log(
                "auto_scheduled",
                f"Video #{item.id} scheduled for automatic publishing "
                f"({AUTOMATION_MODE_LABELS[sched.origin]}) at {sched.scheduled_at} UTC",
                media_id=item.id,
                job_id=job.id,
            )
            await self._notify("auto_scheduled", sched, fresh)
        self.poke()
        return sched

    # ---- individual scheduling & owner actions -----------------------------------------

    async def schedule_individual(self, media_id: int, when: datetime) -> PublishSchedule:
        """Authorize one video for automatic publication at ``when`` (works in any mode).

        Queues the video if needed. If it already has a not-yet-started schedule, that
        schedule is rescheduled instead.
        """
        account_id, account_name, state = await self.destination()
        if account_id is None:
            raise AutomationError(
                "instagram_not_configured", "Instagram publishing isn't configured."
            )
        if state == AUTH_EXPIRED:
            raise AutomationError(
                "instagram_auth",
                "The Instagram access token was rejected. Renew it, then schedule again.",
            )
        item = await self.repos.media.require(media_id)
        if await self.repos.publications.published_for(media_id):
            raise AutomationError(
                "already_published", "This video was already published to Instagram."
            )
        if item.media_status not in (
            MediaStatus.PENDING_REVIEW,
            MediaStatus.APPROVED,
            MediaStatus.QUEUED,
        ):
            raise AutomationError("not_publishable", "This video can't be scheduled.")
        plan = self.publishing.plan(item)
        if not plan.ok:
            raise AutomationError("not_publishable", "Can't publish: " + "; ".join(plan.problems))
        if when <= self.clock() - timedelta(minutes=1):
            raise AutomationError("invalid_time", "That time is in the past.")
        existing = await self.repos.schedules.open_for(media_id)
        if existing is not None:
            return await self.reschedule(existing.id, when)
        if item.media_status != MediaStatus.QUEUED:
            await self.repos.media.transition(media_id, MediaStatus.QUEUED)
        try:
            sched = await self.repos.schedules.create(
                media_id,
                origin="individual",
                scheduled_at=when,
                account_id=account_id,
                account_name=account_name,
                caption_source="Video caption",
            )
        except ScheduleExists as exc:
            if exc.existing is None:
                raise
            return await self.reschedule(exc.existing.id, when)
        await self.repos.events.log(
            "auto_scheduled",
            f"Video #{media_id} scheduled for automatic publishing at {sched.scheduled_at} UTC",
            media_id=media_id,
        )
        self.poke()
        return sched

    async def _require_open(self, schedule_id: int) -> PublishSchedule:
        try:
            sched = await self.repos.schedules.require(schedule_id)
        except NotFound:
            raise AutomationError("not_found", "That schedule no longer exists.", 404) from None
        return sched

    def _not_cancelable(self, sched: PublishSchedule) -> AutomationError:
        if sched.sched_status in (S.CLAIMED, S.PUBLISHING, S.UNCERTAIN):
            return AutomationError(
                "already_publishing",
                "Publishing has already started and can no longer be safely canceled. "
                "Wait for the result.",
                409,
            )
        return AutomationError("not_open", "This schedule is no longer active.", 409)

    async def reschedule(self, schedule_id: int, when: datetime) -> PublishSchedule:
        if when <= self.clock() - timedelta(minutes=1):
            raise AutomationError("invalid_time", "That time is in the past.")
        sched = await self._require_open(schedule_id)
        moved = await self.repos.schedules.transition(
            schedule_id,
            CANCELABLE_SCHEDULE_STATUSES,
            S.SCHEDULED,
            scheduled_at=to_iso(when),
            requested_at=to_iso(when),
            due_seen_at=None,
            claimed_at=None,
            notified_upcoming_at=None,
            hold_reason=None,
            last_error=None,
            publication_id=None,
            attempts=0,
        )
        if moved is None:
            raise self._not_cancelable(await self._require_open(schedule_id))
        await self.repos.events.log(
            "auto_rescheduled",
            f"Automatic publication of video #{sched.media_id} moved to {moved.scheduled_at} UTC",
            media_id=sched.media_id,
        )
        self.poke()
        return moved

    async def cancel(self, schedule_id: int, reason: str = "owner") -> PublishSchedule:
        sched = await self._require_open(schedule_id)
        done = await self.repos.schedules.transition(
            schedule_id, CANCELABLE_SCHEDULE_STATUSES, S.CANCELED, cancel_reason=reason
        )
        if done is None:
            raise self._not_cancelable(sched)
        await self.repos.events.log(
            "auto_canceled",
            f"Automatic publication of video #{sched.media_id} canceled (video kept)",
            media_id=sched.media_id,
        )
        return done

    async def pause_item(self, schedule_id: int) -> PublishSchedule:
        sched = await self._require_open(schedule_id)
        done = await self.repos.schedules.transition(schedule_id, [S.SCHEDULED], S.PAUSED)
        if done is None:
            raise self._not_cancelable(sched)
        await self.repos.events.log(
            "auto_paused",
            f"Automatic publication of video #{sched.media_id} paused",
            media_id=sched.media_id,
        )
        return done

    async def resume_item(self, schedule_id: int) -> PublishSchedule:
        """Resume a paused schedule. If its time has passed, it becomes due now (spaced)."""
        sched = await self._require_open(schedule_id)
        now = self.clock()
        when = max(sched.when, now)
        if when <= now:
            when = await self.next_slot(now)
        done = await self.repos.schedules.transition(
            schedule_id,
            [S.PAUSED],
            S.SCHEDULED,
            scheduled_at=to_iso(when),
            due_seen_at=None,
            notified_upcoming_at=None if when > sched.when else sched.notified_upcoming_at,
        )
        if done is None:
            raise self._not_cancelable(sched)
        await self.repos.events.log(
            "auto_resumed",
            f"Automatic publication of video #{sched.media_id} resumed",
            media_id=sched.media_id,
        )
        self.poke()
        return done

    # ---- the worker loop ---------------------------------------------------------------

    def poke(self) -> None:
        self._wake.set()

    async def recover(self) -> int:
        """After a restart: schedules claimed but never started go back to SCHEDULED.

        A claim and its publication are created atomically, so CLAIMED with no publication
        means nothing was sent to Meta. Nothing is published here.
        """
        count = 0
        for sched in await self.repos.schedules.list_by_status([S.CLAIMED]):
            if await self.repos.schedules.transition(
                sched.id, [S.CLAIMED], S.SCHEDULED, claimed_at=None
            ):
                count += 1
        if count:
            log.info("Released %d interrupted automatic publication claim(s)", count)
        return count

    async def run_forever(self) -> None:
        while True:
            try:
                await self.tick()
                self.last_tick_error = None
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.last_tick_error = type(exc).__name__
                log.exception("Publishing automation loop error")
            self._wake.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), timeout=self.interval)

    async def tick(self, now: datetime | None = None) -> TickResult:
        async with self._tick_lock:
            now = now or self.clock()
            self.last_tick_at = now
            result = TickResult()
            result.settled = await self._settle(now)
            if self.paused:
                return result
            result.notices = await self._upcoming(now)
            await self._release_stale_claims(now)
            if await self._hold_if_unavailable(now):
                return result
            result.missed = await self._detect_missed(now)
            result.started = await self._start_next(now)
            return result

    # -- 1. settle finished publications

    async def _settle(self, now: datetime) -> int:
        settled = 0
        for sched in await self.repos.schedules.list_by_status([S.PUBLISHING, S.UNCERTAIN]):
            if not sched.publication_id:
                continue
            pub = await self.repos.publications.get(sched.publication_id)
            if pub is None or (pub.is_open and pub.pub_status != P.UNCERTAIN):
                continue
            if await self._settle_one(sched, pub, now):
                settled += 1
        return settled

    async def _settle_one(self, sched: PublishSchedule, pub: Publication, now: datetime) -> bool:
        current = [sched.sched_status]
        status = pub.pub_status
        if status == P.PUBLISHED:
            done = await self.repos.schedules.transition(sched.id, current, S.PUBLISHED)
            if done:
                await self.repos.events.log(
                    "auto_published",
                    f"Video #{sched.media_id} published automatically"
                    + (f" ({pub.permalink})" if pub.permalink else ""),
                    media_id=sched.media_id,
                )
            return done is not None
        if status == P.UNCERTAIN:
            if sched.sched_status == S.UNCERTAIN:
                return False
            done = await self.repos.schedules.transition(
                sched.id, current, S.UNCERTAIN, last_error=pub.error_message
            )
            return done is not None
        if status != P.FAILED:
            return False
        item = await self.repos.media.get(sched.media_id)
        kind = pub.error_kind
        code = (pub.error_code or "").upper()
        if code == "INTERRUPTED":
            # Interrupted by a restart before publishing: nothing was posted. It goes back
            # to its schedule as of when it started, so the missed-schedule policy decides
            # if the downtime was long.
            done = await self.repos.schedules.transition(
                sched.id,
                current,
                S.SCHEDULED,
                scheduled_at=pub.created_at,
                due_seen_at=None,
                claimed_at=None,
                publication_id=None,
            )
            return done is not None
        _acct, _name, state = await self.destination()
        if kind == "auth" or state == AUTH_EXPIRED:
            done = await self.repos.schedules.transition(
                sched.id, current, S.HELD, hold_reason="auth", last_error=pub.error_message
            )
            if done and item:
                await self._log_hold(done, item)
            return done is not None
        retry_kind = (
            "rate"
            if kind == "rate"
            else "transient"
            if kind in ("network", "transient") or code == "PROCESSING_TIMEOUT"
            else None
        )
        attempts = sched.attempts + 1
        if retry_kind and attempts < MAX_ATTEMPTS:
            when = now + RETRY_DELAYS[retry_kind] * attempts
            done = await self.repos.schedules.transition(
                sched.id,
                current,
                S.SCHEDULED,
                scheduled_at=to_iso(when),
                attempts=attempts,
                due_seen_at=None,
                claimed_at=None,
                publication_id=None,
                last_error=pub.error_message,
            )
            if done:
                await self.repos.events.log(
                    "auto_retry",
                    f"Automatic publication of video #{sched.media_id} failed safely "
                    f"(nothing was posted); retry {attempts} at {done.scheduled_at} UTC",
                    level="warning",
                    media_id=sched.media_id,
                )
            return done is not None
        done = await self.repos.schedules.transition(
            sched.id,
            current,
            S.FAILED,
            attempts=attempts,
            last_error=pub.error_message,
            hold_reason="retries_exhausted" if retry_kind else None,
        )
        return done is not None

    # -- 2. notices

    async def _upcoming(self, now: datetime) -> int:
        lead_minutes = self.settings.current.automation_upcoming_minutes
        if lead_minutes <= 0:
            return 0
        sent = 0
        lead = timedelta(minutes=lead_minutes)
        for sched in await self.repos.schedules.list_by_status(
            [S.SCHEDULED], due_before=now + lead
        ):
            if sched.notified_upcoming_at or sched.when - now < UPCOMING_MIN_LEAD:
                continue
            if not await self.repos.schedules.claim_upcoming_notice(sched.id, now):
                continue
            item = await self.repos.media.get(sched.media_id)
            if item is not None:
                await self._notify("auto_upcoming", sched, item)
                sent += 1
        return sent

    # -- 3. availability, missed schedules

    async def _release_stale_claims(self, now: datetime) -> None:
        for sched in await self.repos.schedules.list_by_status([S.CLAIMED]):
            claimed = from_iso(sched.claimed_at)
            if claimed is None or now - claimed > STALE_CLAIM:
                await self.repos.schedules.transition(
                    sched.id, [S.CLAIMED], S.SCHEDULED, claimed_at=None
                )

    async def _hold_if_unavailable(self, now: datetime) -> bool:
        """With Instagram unavailable, due items are held (not retried in a loop)."""
        account_id, _name, state = await self.destination()
        if account_id is not None and state != AUTH_EXPIRED:
            return False
        reason = "instagram_unavailable" if account_id is None else "auth"
        for sched in await self.repos.schedules.list_by_status([S.SCHEDULED], due_before=now):
            done = await self.repos.schedules.transition(
                sched.id, [S.SCHEDULED], S.HELD, hold_reason=reason
            )
            item = await self.repos.media.get(sched.media_id)
            if done and item:
                await self._log_hold(done, item)
                await self._attention(done, item)
        return True

    async def _detect_missed(self, now: datetime) -> int:
        policy = self.settings.current.automation_missed_policy
        missed = 0
        for sched in await self.repos.schedules.list_by_status([S.SCHEDULED], due_before=now):
            if sched.due_seen_at is not None:
                continue
            if now - sched.when <= self.grace or policy == "publish":
                await self.repos.schedules.update_if(
                    sched.id, [S.SCHEDULED], due_seen_at=to_iso(now)
                )
                if now - sched.when > self.grace:
                    missed += 1
                    await self.repos.events.log(
                        "auto_missed",
                        f"Automatic publication of video #{sched.media_id} was missed "
                        "(RepostKit offline or paused); publishing when available",
                        level="warning",
                        media_id=sched.media_id,
                    )
                continue
            missed += 1
            item = await self.repos.media.get(sched.media_id)
            if policy == "cancel":
                done = await self.repos.schedules.transition(
                    sched.id, [S.SCHEDULED], S.CANCELED, cancel_reason="missed"
                )
                text = "was missed and has been canceled (the video is kept)"
            else:
                done = await self.repos.schedules.transition(
                    sched.id, [S.SCHEDULED], S.HELD, hold_reason="missed"
                )
                text = "was missed and is held for your review"
            if done and item:
                await self.repos.events.log(
                    "auto_missed",
                    f"Automatic publication of video #{sched.media_id} {text}",
                    level="warning",
                    media_id=sched.media_id,
                )
                await self._attention(done, item)
        return missed

    # -- 4. start at most one publication

    async def _start_next(self, now: datetime) -> int:
        if await self.repos.publications.running():
            return 0  # one publication per account at a time
        due = [
            d
            for d in await self.repos.schedules.list_by_status([S.SCHEDULED], due_before=now)
            if d.due_seen_at is not None
        ]
        if not due:
            return 0
        sched = due[0]
        last = from_iso(await self.repos.publications.last_activity_at())
        minutes = self.settings.current.automation_interval_minutes
        if last is not None:
            gap = timedelta(minutes=minutes)
            if now - sched.when > self.grace:
                gap = max(gap, CATCH_UP_GAP)  # never fire an overdue backlog in a burst
            eligible = last + gap
            if eligible > now:
                if minutes > 0 and eligible > sched.when:
                    # Make the real time visible; it's re-checked again when it comes due.
                    await self.repos.schedules.update_if(
                        sched.id, [S.SCHEDULED], scheduled_at=to_iso(eligible), due_seen_at=None
                    )
                return 0
        claimed = await self.repos.schedules.claim(sched.id, now)
        if claimed is None:
            return 0
        return 1 if await self._execute(claimed) else 0

    async def _execute(self, sched: PublishSchedule) -> bool:
        """Re-check everything, then hand the claimed schedule to the publisher."""
        claimed = [S.CLAIMED]
        if self.paused:
            await self.repos.schedules.transition(sched.id, claimed, S.SCHEDULED, claimed_at=None)
            return False
        item = await self.repos.media.get(sched.media_id)
        if item is None or item.media_status != MediaStatus.QUEUED:
            await self.repos.schedules.transition(
                sched.id, claimed, S.CANCELED, cancel_reason="not_queued"
            )
            return False
        if await self.repos.publications.published_for(item.id):
            await self.repos.schedules.transition(
                sched.id, claimed, S.CANCELED, cancel_reason="already_published"
            )
            return False
        account_id, _name, _state = await self.destination()
        if sched.account_id and account_id and sched.account_id != account_id:
            done = await self.repos.schedules.transition(
                sched.id,
                claimed,
                S.HELD,
                hold_reason="instagram_unavailable",
                last_error="The configured Instagram account changed since this was scheduled.",
            )
            if done:
                await self._log_hold(done, item)
                await self._attention(done, item)
            return False
        try:
            pub = await self.publishing.start(item.id, None, schedule_id=sched.id)
        except PublishError as exc:
            return await self._start_refused(sched, item, exc.code, exc.message)
        except OpenPublicationExists:
            return await self._start_refused(
                sched, item, "OPEN_PUBLICATION", "Another publication of this video is open."
            )
        except InvalidTransition:
            return await self._start_refused(sched, item, "NOT_PUBLISHABLE", "Not publishable.")
        log.info("Automatic publication #%s started for video #%s", pub.id, item.id)
        return True

    async def _start_refused(
        self, sched: PublishSchedule, item: MediaItem, code: str, message: str
    ) -> bool:
        claimed = [S.CLAIMED]
        if code == "ACCOUNT_BUSY":
            await self.repos.schedules.transition(sched.id, claimed, S.SCHEDULED, claimed_at=None)
            return False
        if code == "SUPERSEDED":
            return False
        if code == "ALREADY_PUBLISHED":
            await self.repos.schedules.transition(
                sched.id, claimed, S.CANCELED, cancel_reason="already_published"
            )
            return False
        reason = {
            "AUTH_EXPIRED": "auth",
            "NOT_CONFIGURED": "instagram_unavailable",
            "OPEN_PUBLICATION": "open_publication",
        }.get(code, "media_invalid")
        done = await self.repos.schedules.transition(
            sched.id, claimed, S.HELD, hold_reason=reason, last_error=message[:500]
        )
        if done:
            await self._log_hold(done, item)
            await self._attention(done, item)
        return False

    # ---- helpers -----------------------------------------------------------------------

    async def _log_hold(self, sched: PublishSchedule, item: MediaItem) -> None:
        await self.repos.events.log(
            "auto_held",
            f"Automatic publication of video #{item.id} held: {hold_text(sched)}",
            level="warning",
            media_id=item.id,
        )

    async def _attention(self, sched: PublishSchedule, item: MediaItem) -> None:
        await self._notify("auto_attention", sched, item, hold_text(sched))

    async def _notify(self, method: str, *args: Any) -> None:
        try:
            await getattr(self.notifier, method)(*args)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Automation notifier %s failed", method)

    # ---- status ------------------------------------------------------------------------

    async def status(self) -> dict[str, Any]:
        s = self.settings.current
        account_id, account_name, state = await self.destination()
        if s.automation_mode != "manual" and (account_id is None or state == AUTH_EXPIRED):
            overall = "instagram_unavailable"
        elif s.automation_paused:
            overall = "paused"
        elif s.automation_mode == "manual":
            overall = "manual"
        else:
            overall = "active"
        nxt = await self.repos.schedules.next_scheduled()
        schedules = self.repos.schedules
        last_auto = await self.repos.publications.last_auto()
        return {
            "mode": s.automation_mode,
            "mode_label": AUTOMATION_MODE_LABELS[s.automation_mode],
            "state": overall,
            "paused": s.automation_paused,
            "enabled_at": s.automation_enabled_at,
            "account_name": account_name,
            "instagram_configured": account_id is not None,
            "connection_state": state,
            "scheduled": await schedules.count_by_status([S.SCHEDULED]),
            "paused_items": await schedules.count_by_status([S.PAUSED]),
            "attention": await schedules.count_by_status([S.HELD, S.UNCERTAIN, S.FAILED]),
            "publishing": await schedules.count_by_status([S.CLAIMED, S.PUBLISHING]),
            "overdue": await self.overdue_count(),
            "next": {"schedule_id": nxt.id, "media_id": nxt.media_id, "at": nxt.scheduled_at}
            if nxt
            else None,
            "last_auto": {
                "status": last_auto.status,
                "media_id": last_auto.media_id,
                "at": last_auto.finished_at or last_auto.created_at,
                "permalink": last_auto.permalink,
            }
            if last_auto
            else None,
            "scheduler": {
                "last_tick_at": to_iso(self.last_tick_at) if self.last_tick_at else None,
                "error": self.last_tick_error,
                "interval_seconds": self.interval,
                "grace_minutes": int(self.grace.total_seconds() // 60),
            },
        }
