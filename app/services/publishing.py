"""User-triggered Instagram Reels publishing with persistent state and duplicate prevention.

Lifecycle of one publication (one row in ``publications``)::

    PREPARING → UPLOADING → PROCESSING → PUBLISHING → PUBLISHED
        ↘            ↘            ↘             ↘
         FAILED       FAILED       FAILED        UNCERTAIN ──(reconcile)──→ PUBLISHED / FAILED

Safety rules:

* Only ``media_publish`` can create a post, and it is called at most once per user action.
  ``publish_requested_at`` is persisted *before* the call.
* Failures before ``media_publish`` can never have created a post → FAILED, safe to retry.
* A timeout, network error or 5xx from ``media_publish`` is **ambiguous** → UNCERTAIN.
  RepostKit then asks Meta for the container's status: ``PUBLISHED`` means it was posted;
  ``FINISHED`` means it was not. It never re-sends the request on its own. Finishing an
  uncertain publication reuses the *same* container, which Meta can publish only once.
* The database allows one open publication per video (partial unique index), so repeated
  taps and restarts cannot start a second one, and a video already published through the
  API is never published again by RepostKit.
* A video is marked published only after the API confirms it.

V2.4: the same pipeline serves manual and automatic publications. A manual publication
starts from an explicit tap; an automatic one is started only by ``AutomationService`` for
a schedule the owner authorized, and only through ``start(..., schedule_id=...)``. Both go
through the same row-level safeguards (one open publication per video, one running
publication per account, schedule linking — see ``PublicationRepository.create``).
Reminders stay reminders: they never start anything here.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from app.database import Repositories
from app.database.models import (
    InvalidTransition,
    MediaItem,
    MediaStatus,
    Publication,
    PublicationStatus,
)
from app.database.repositories import AccountBusy, ScheduleSuperseded
from app.publishers.base import Publisher
from app.publishers.instagram import GraphError, with_retries
from app.services.captions import MAX_CAPTION, MAX_TAGS
from app.services.media import MediaTools
from app.services.storage import Storage, StorageError
from app.utils.timeutil import from_iso, now_iso, utcnow

log = logging.getLogger(__name__)

PUBLISHABLE = (MediaStatus.APPROVED, MediaStatus.QUEUED)
P = PublicationStatus

# Reels requirements (Meta "IG User Media" reference): MP4/MOV, H.264 or HEVC, AAC audio,
# 3 s – 15 min, ≤ 300 MB, ≤ 1920 px wide, moov atom at the front.
REELS_CONTAINERS = {"mov", "mp4", "m4a", "3gp", "3g2", "mj2"}  # ffprobe's mov/mp4 family
REELS_VIDEO_CODECS = {"h264", "hevc"}
REELS_AUDIO_CODECS = {"aac", None}
REELS_MIN_SECONDS = 3
REELS_MAX_SECONDS = 15 * 60
REELS_MAX_BYTES = 300 * 1024 * 1024
REELS_MAX_WIDTH = 1920

# Connection states shown in Telegram.
NOT_CONFIGURED = "not_configured"
UNVERIFIED = "unverified"
CONNECTED = "connected"
AUTH_EXPIRED = "auth_expired"
UNAVAILABLE = "unavailable"
VERIFIED = "verified"
CONNECTION_LABELS = {
    NOT_CONFIGURED: "⚪ Not configured",
    UNVERIFIED: "🟡 Configured but unverified",
    CONNECTED: "🟢 Connected",
    AUTH_EXPIRED: "🔴 Authentication expired",
    UNAVAILABLE: "🟠 Unavailable",
    VERIFIED: "✅ Operationally verified",
}
_STATE_KEY = "ig_connection"
TOKEN_WARNING_DAYS = 7

KIND_MESSAGES = {
    "auth": "Instagram rejected the access token (expired, revoked or wrong account). "
    "Create a new token — see docs/INSTAGRAM_PUBLISHING.md.",
    "rate": "Instagram's publishing limit was reached. Try again later.",
    "permission": "The access token is missing the content-publishing permission.",
    "network": "Couldn't reach Instagram.",
    "transient": "Instagram reported a temporary problem. Try again in a few minutes.",
}


class PublishError(Exception):
    """A local reason why a video can't be published (nothing was sent to Meta)."""

    def __init__(self, message: str, code: str = "NOT_PUBLISHABLE") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


@dataclass
class ConnectionStatus:
    state: str
    detail: str = ""
    account_name: str | None = None
    checked_at: str | None = None
    warnings: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        return CONNECTION_LABELS[self.state]

    @property
    def usable(self) -> bool:
        return self.state in (UNVERIFIED, CONNECTED, VERIFIED, UNAVAILABLE)


@dataclass
class PublishPlan:
    path: Path | None = None
    variant: str | None = None  # "original" | "preview"
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.path is not None and not self.problems


def reels_problems(
    *,
    container: str | None,
    video_codec: str | None,
    audio_codec: str | None,
    duration: float | None,
    size: int | None,
    width: int | None,
) -> list[str]:
    """Known incompatibilities with Instagram Reels. Unknown values are not flagged."""
    problems = []
    if container and container not in REELS_CONTAINERS:
        problems.append(f"container {container} (needs MP4/MOV)")
    if video_codec and video_codec not in REELS_VIDEO_CODECS:
        problems.append(f"video codec {video_codec} (needs H.264/HEVC)")
    if audio_codec not in REELS_AUDIO_CODECS:
        problems.append(f"audio codec {audio_codec} (needs AAC)")
    if duration is not None and duration < REELS_MIN_SECONDS:
        problems.append(f"too short ({duration:.1f}s, minimum {REELS_MIN_SECONDS}s)")
    if duration is not None and duration > REELS_MAX_SECONDS:
        problems.append("longer than 15 minutes")
    if size is not None and size > REELS_MAX_BYTES:
        problems.append("larger than 300 MB")
    if width is not None and width > REELS_MAX_WIDTH:
        problems.append(f"wider than {REELS_MAX_WIDTH}px")
    return problems


def caption_problems(caption: str) -> list[str]:
    problems = []
    if len(caption) > MAX_CAPTION:
        problems.append(f"caption longer than {MAX_CAPTION} characters")
    tags = len(re.findall(r"(?<!\w)#\w+", caption))
    if tags > MAX_TAGS:
        problems.append(f"caption has {tags} hashtags (Instagram allows {MAX_TAGS})")
    mentions = len(re.findall(r"(?<!\w)@[\w.]+", caption))
    if mentions > 20:
        problems.append(f"caption has {mentions} @mentions (Instagram allows 20)")
    return problems


def friendly_error(exc: GraphError) -> str:
    if exc.kind == "rate" and exc.subcode == 2207042:
        return "Instagram's daily publishing limit for this account was reached. Try tomorrow."
    if exc.kind in KIND_MESSAGES:
        return KIND_MESSAGES[exc.kind]
    detail = exc.user_message or exc.message
    return f"Instagram rejected the request: {detail}"


class PublicationObserver(Protocol):
    async def publication_updated(self, pub: Publication) -> None: ...
    async def publication_finished(self, pub: Publication) -> None: ...


class NullPublicationObserver:
    async def publication_updated(self, pub: Publication) -> None:
        return None

    async def publication_finished(self, pub: Publication) -> None:
        return None


class PublishingService:
    def __init__(
        self,
        *,
        repos: Repositories,
        storage: Storage,
        media_tools: MediaTools,
        client: Publisher | None,
        share_to_feed: bool = True,
        token_expires_at: date | None = None,
        partially_configured: bool = False,
        observer: PublicationObserver | None = None,
        redactor: Callable[[str], str] = lambda s: s,
        poll_interval: float = 30,
        poll_timeout: float = 600,
        retry_delay: float = 2.0,
    ) -> None:
        self.repos = repos
        self.storage = storage
        self.media_tools = media_tools
        self.client = client
        self.share_to_feed = share_to_feed
        self.token_expires_at = token_expires_at
        self.partially_configured = partially_configured
        self.observer: PublicationObserver = observer or NullPublicationObserver()
        self.redact = redactor
        self.poll_interval = poll_interval
        self.poll_timeout = poll_timeout
        self.retry_delay = retry_delay
        self._tasks: dict[int, asyncio.Task[None]] = {}

    @property
    def configured(self) -> bool:
        return self.client is not None

    # ---- connection status -------------------------------------------------------------

    async def _stored_state(self) -> dict[str, Any]:
        value = (await self.repos.settings.all()).get(_STATE_KEY)
        if not isinstance(value, dict) or not self.client:
            return {}
        if value.get("user_id") != self.client.user_id:
            return {}  # credentials changed since the last check
        return value

    async def _save_state(self, state: str, detail: str, account: str | None = None) -> None:
        assert self.client is not None
        await self.repos.settings.set_many(
            {
                _STATE_KEY: {
                    "state": state,
                    "detail": self.redact(detail)[:300],
                    "account": account,
                    "user_id": self.client.user_id,
                    "checked_at": now_iso(),
                }
            }
        )

    def token_warnings(self, today: date | None = None) -> tuple[bool, list[str]]:
        """(expired, warnings) based on INSTAGRAM_TOKEN_EXPIRES_AT, if the owner set it."""
        if not self.token_expires_at:
            return False, []
        today = today or utcnow().date()
        days = (self.token_expires_at - today).days
        if days < 0:
            return True, [f"Access token expired on {self.token_expires_at.isoformat()}."]
        if days <= TOKEN_WARNING_DAYS:
            return False, [f"Access token expires in {days} day(s) — renew it soon."]
        return False, []

    async def connection_status(self) -> ConnectionStatus:
        if self.client is None:
            detail = (
                "INSTAGRAM_ACCESS_TOKEN and INSTAGRAM_USER_ID must both be set"
                if self.partially_configured
                else "optional — RepostKit works without it"
            )
            return ConnectionStatus(NOT_CONFIGURED, detail)
        stored = await self._stored_state()
        expired, warnings = self.token_warnings()
        if not self.client.documented_local_upload:
            warnings.append(
                "Instagram Login: Meta documents local-file uploads only for Facebook Login, "
                "so publishing with this login type is unverified."
            )
        state = stored.get("state") or UNVERIFIED
        if expired:
            state = AUTH_EXPIRED
        elif state == CONNECTED and await self.repos.publications.last_published():
            state = VERIFIED
        detail = stored.get("detail") or "credentials set; not checked yet"
        return ConnectionStatus(
            state,
            detail,
            account_name=stored.get("account"),
            checked_at=stored.get("checked_at"),
            warnings=warnings,
        )

    async def check_connection(self) -> ConnectionStatus:
        """Ask Meta who the token belongs to (read-only)."""
        if self.client is None:
            return await self.connection_status()
        client = self.client
        try:
            account = await with_retries(client.account, delay=self.retry_delay)
        except GraphError as exc:
            state = AUTH_EXPIRED if exc.kind == "auth" else UNAVAILABLE
            await self._save_state(state, f"{friendly_error(exc)} ({exc.code_label})")
            return await self.connection_status()
        name = f"@{account.username}" if account.username else f"account {account.id}"
        detail = f"token accepted for {name}"
        with contextlib.suppress(GraphError):
            limit = await client.publishing_limit()
            if limit is not None:
                total = f"/{limit.total}" if limit.total else ""
                detail += f" · {limit.usage}{total} API posts in the last 24 h"
        await self._save_state(CONNECTED, detail, name)
        return await self.connection_status()

    # ---- planning ----------------------------------------------------------------------

    def _file(self, rel: str | None) -> Path | None:
        if not rel:
            return None
        try:
            path = self.storage.resolve(rel)
        except StorageError:
            return None
        return path if path.is_file() else None

    def plan(self, item: MediaItem) -> PublishPlan:
        """Which file would be uploaded, and why it might not work. Purely local."""
        plan = PublishPlan()
        plan.problems += caption_problems(item.caption)
        if item.files_deleted or not item.original_path:
            plan.problems.append("the video's files were deleted from storage")
            return plan
        original = self._file(item.original_path)
        if original is None:
            plan.problems.append("the original file is missing from storage")
            return plan
        orig_problems = reels_problems(
            container=item.container,
            video_codec=item.video_codec,
            audio_codec=item.audio_codec,
            duration=item.duration,
            size=item.file_size,
            width=item.width,
        )
        if not orig_problems:
            plan.path, plan.variant = original, "original"
        else:
            preview = self._file(item.preview_path)
            preview_problems = (
                reels_problems(
                    container="mp4",
                    video_codec="h264",
                    audio_codec="aac",
                    duration=item.duration,
                    size=item.preview_size,
                    width=None,
                )
                if preview
                else ["no preview"]
            )
            if preview and not preview_problems:
                plan.path, plan.variant = preview, "preview"
                plan.warnings.append(
                    "The original isn't Reels-compatible ("
                    + "; ".join(orig_problems)
                    + "), so the compressed preview will be published."
                )
            else:
                plan.problems.append("not Reels-compatible: " + "; ".join(orig_problems))
        if item.video_codec is None:
            plan.warnings.append("Video format couldn't be verified (FFprobe unavailable).")
        if not self.media_tools.can_transcode:
            plan.warnings.append(
                "FFmpeg is unavailable, so the file is uploaded as stored; Instagram may "
                "reject MP4s whose index is not at the start."
            )
        return plan

    # ---- starting ----------------------------------------------------------------------

    async def start(
        self, media_id: int, chat_id: int | None, *, schedule_id: int | None = None
    ) -> Publication:
        """Create the publication row (atomic duplicate guard) and start it in the background.

        ``schedule_id`` marks an automatic publication (V2.4); the schedule must still be
        claimed by the caller. Raises PublishError / OpenPublicationExists without
        contacting Meta.
        """
        if self.client is None:
            raise PublishError("Instagram publishing is not configured.", "NOT_CONFIGURED")
        item = await self.repos.media.require(media_id)
        if item.media_status not in PUBLISHABLE:
            raise PublishError("Only approved or queued videos can be published.")
        if await self.repos.publications.published_for(media_id):
            raise PublishError(
                "This video was already published to Instagram by RepostKit.", "ALREADY_PUBLISHED"
            )
        plan = self.plan(item)
        if not plan.ok:
            raise PublishError("Can't publish: " + "; ".join(plan.problems))
        status = await self.connection_status()
        if status.state == AUTH_EXPIRED:
            raise PublishError(
                "The Instagram access token has expired. Renew it, then check the connection.",
                "AUTH_EXPIRED",
            )
        try:
            pub = await self.repos.publications.create(
                media_id,
                caption=item.caption.strip(),
                account_id=self.client.user_id,
                account_name=status.account_name,
                chat_id=chat_id,
                schedule_id=schedule_id,
            )
        except AccountBusy as exc:
            raise PublishError(
                "Another video is being published to this Instagram account right now "
                f"(video #{exc.running.media_id}). Wait for it to finish, then try again.",
                "ACCOUNT_BUSY",
            ) from None
        except ScheduleSuperseded:
            raise PublishError(
                "The automatic schedule changed before publishing started.", "SUPERSEDED"
            ) from None
        kind = "automatic" if schedule_id is not None else "manual"
        await self.repos.events.log(
            "publish_started",
            f"Publishing video #{media_id} to Instagram ({kind}, publication #{pub.id})",
            media_id=media_id,
        )
        self._spawn(pub.id, self._run(pub.id))
        return pub

    def _spawn(self, pub_id: int, coro) -> None:  # type: ignore[no-untyped-def]
        task = asyncio.create_task(coro, name=f"publication-{pub_id}")
        self._tasks[pub_id] = task
        task.add_done_callback(lambda t, pid=pub_id: self._tasks.pop(pid, None))

    def is_running(self, pub_id: int) -> bool:
        task = self._tasks.get(pub_id)
        return task is not None and not task.done()

    async def wait_idle(self) -> None:
        while self._tasks:
            await asyncio.gather(*list(self._tasks.values()), return_exceptions=True)

    async def shutdown(self) -> None:
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    # ---- the pipeline ------------------------------------------------------------------

    async def _run(self, pub_id: int) -> None:
        assert self.client is not None
        client = self.client
        workdir = self.storage.temp / f"pub-{int(pub_id)}"
        try:
            pub = await self.repos.publications.require(pub_id)
            item = await self.repos.media.require(pub.media_id)
            plan = self.plan(item)
            if not plan.ok or plan.path is None:
                raise PublishError("Can't publish: " + "; ".join(plan.problems))
            path = plan.path
            if self.media_tools.can_transcode:
                workdir.mkdir(parents=True, exist_ok=True)
                candidate = workdir / "reel.mp4"
                if await self.media_tools.remux_faststart(path, candidate):
                    path = candidate
            await self._notify("publication_updated", pub)

            limit = None
            try:
                limit = await client.publishing_limit()
            except GraphError as exc:
                if exc.kind == "auth":
                    raise
                log.info("Publishing-limit check unavailable: %s", exc.code_label)
            if limit and limit.total and limit.usage >= limit.total:
                raise GraphError(f"publishing quota used: {limit.usage}/{limit.total}", kind="rate")

            container_id, uri = await client.create_reels_container(
                pub.caption, share_to_feed=self.share_to_feed
            )
            pub = await self._advance(
                pub_id,
                P.PREPARING,
                P.UPLOADING,
                container_id=container_id,
                source_variant=plan.variant,
            )
            await client.upload(uri, path)
            pub = await self._advance(pub_id, P.UPLOADING, P.PROCESSING)
            final = await self._wait_ready(pub)
            if final == "PUBLISHED":
                # Shouldn't happen before media_publish, but the API is the source of truth.
                await self._mark_published(pub, None)
                return
            if final in ("ERROR", "EXPIRED"):
                fresh = await self.repos.publications.require(pub_id)
                raise GraphError(
                    f"Instagram couldn't process the video (container {final}"
                    + (f", {fresh.container_status}" if fresh.container_status else "")
                    + ")",
                    kind="invalid",
                    user_message="Instagram couldn't process this video. Nothing was published.",
                )
            if final != "FINISHED":
                raise PublishError(
                    "Instagram was still processing the video after "
                    f"{int(self.poll_timeout // 60)} min; nothing was published. Try again later.",
                    "PROCESSING_TIMEOUT",
                )
            await self._publish(pub_id)
        except asyncio.CancelledError:
            raise  # stays open in the DB → handled by resume_interrupted() on next start
        except GraphError as exc:
            await self._fail_before_publish(pub_id, exc)
        except PublishError as exc:
            await self._fail_before_publish(pub_id, None, exc.message, exc.code)
        except _Superseded:
            return
        except Exception as exc:
            log.exception("Publication %s crashed", pub_id)
            await self._fail_before_publish(pub_id, None, f"Unexpected error: {exc!r}", "INTERNAL")
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    async def _advance(self, pub_id: int, current: P, target: P, **values: Any) -> Publication:
        pub = await self.repos.publications.transition(pub_id, [current], target, **values)
        if pub is None:
            raise _Superseded
        await self._notify("publication_updated", pub)
        return pub

    async def _wait_ready(self, pub: Publication) -> str:
        assert self.client is not None and pub.container_id
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.poll_timeout
        code = "IN_PROGRESS"
        while True:
            try:
                status = await with_retries(
                    lambda: self.client.container_status(pub.container_id),  # type: ignore[union-attr,arg-type]
                    delay=self.retry_delay,
                )
            except GraphError as exc:
                if exc.kind == "auth":
                    raise
                status = None
                log.warning("Container status check failed for #%s: %s", pub.id, exc.code_label)
            if status is not None:
                code = status.status_code
                await self.repos.publications.update(
                    pub.id,
                    container_status=code + (f" ({status.status})" if status.status else ""),
                )
                if code != "IN_PROGRESS":
                    return code
            if loop.time() >= deadline:
                return code
            await asyncio.sleep(self.poll_interval)

    async def _publish(self, pub_id: int) -> None:
        """The single non-idempotent step. Called once per user action, never in a loop."""
        assert self.client is not None
        pub = await self.repos.publications.transition(
            pub_id,
            [P.PROCESSING, P.UNCERTAIN],
            P.PUBLISHING,
            publish_requested_at=now_iso(),
            error_code=None,
            error_subcode=None,
            error_message=None,
            error_detail=None,
        )
        if pub is None or not pub.container_id:
            return
        await self._notify("publication_updated", pub)
        try:
            remote_id = await self.client.publish(pub.container_id)
        except GraphError as exc:
            if exc.kind == "auth":
                await self._save_state(AUTH_EXPIRED, friendly_error(exc))
            # Never retry blindly: ask Meta what happened to this container.
            code = await self._container_code(pub)
            if code == "PUBLISHED":
                await self._mark_published(pub, None)
            elif not exc.ambiguous and code in ("FINISHED", "ERROR", "EXPIRED"):
                await self._finish_failed(pub, exc, friendly_error(exc))
            else:
                await self._mark_uncertain(pub, exc)
            return
        await self._mark_published(pub, remote_id)

    async def _container_code(self, pub: Publication) -> str | None:
        assert self.client is not None and pub.container_id
        try:
            status = await with_retries(
                lambda: self.client.container_status(pub.container_id),  # type: ignore[union-attr,arg-type]
                delay=self.retry_delay,
            )
        except GraphError as exc:
            log.warning("Could not reconcile publication #%s: %s", pub.id, exc.code_label)
            return None
        await self.repos.publications.update(pub.id, container_status=status.status_code)
        return status.status_code

    async def _find_remote(self, pub: Publication) -> tuple[str | None, str | None]:
        """Best-effort lookup of the posted media by caption and time (for reconciliation)."""
        assert self.client is not None
        try:
            recent = await with_retries(self.client.recent_media, delay=self.retry_delay)
        except GraphError:
            return None, None
        since = from_iso(pub.publish_requested_at or pub.created_at)
        want = (pub.caption or "").strip()
        for media in recent:
            when = _parse_meta_time(media.timestamp)
            if since and when and when < since.replace(microsecond=0) - _SLACK:
                continue
            if (media.caption or "").strip() == want:
                return media.id, media.permalink
        return None, None

    async def _mark_published(self, pub: Publication, remote_id: str | None) -> None:
        assert self.client is not None
        permalink = None
        if remote_id:
            with contextlib.suppress(GraphError):
                details = await with_retries(
                    lambda: self.client.media(remote_id),  # type: ignore[union-attr]
                    delay=self.retry_delay,
                )
                permalink = details.permalink
        else:
            remote_id, permalink = await self._find_remote(pub)
        done = await self.repos.publications.transition(
            pub.id,
            [P.PUBLISHING, P.UNCERTAIN, P.PROCESSING],
            P.PUBLISHED,
            remote_media_id=remote_id,
            permalink=permalink,
            published_at=now_iso(),
            container_status="PUBLISHED",
            error_code=None,
            error_subcode=None,
            error_message=None,
            error_detail=None,
        )
        if done is None:
            return
        try:
            await self.repos.media.transition(done.media_id, MediaStatus.MARKED_PUBLISHED)
        except InvalidTransition as exc:
            log.warning("Published #%s but couldn't update the video status: %s", done.id, exc)
        await self.repos.events.log(
            "ig_published",
            f"Video #{done.media_id} published to Instagram"
            + (f" ({permalink})" if permalink else ""),
            media_id=done.media_id,
        )
        stored = await self._stored_state()
        if stored.get("state") in (None, UNVERIFIED, UNAVAILABLE, CONNECTED):
            await self._save_state(
                CONNECTED, "publishing confirmed by Instagram", stored.get("account")
            )
        await self._notify("publication_finished", done)

    async def _mark_uncertain(self, pub: Publication, exc: GraphError) -> None:
        done = await self.repos.publications.transition(
            pub.id,
            [P.PUBLISHING],
            P.UNCERTAIN,
            error_code=str(exc.code) if exc.code is not None else exc.kind.upper(),
            error_subcode=str(exc.subcode) if exc.subcode else None,
            error_message="The publish request got no reliable answer. RepostKit will not "
            "re-send it automatically — check the status before doing anything else.",
            error_detail=self.redact(f"{exc.code_label}: {exc.message}"),
        )
        if done is None:
            return
        await self.repos.events.log(
            "ig_uncertain",
            f"Publication #{done.id} of video #{done.media_id}: outcome uncertain",
            level="warning",
            media_id=done.media_id,
        )
        await self._notify("publication_finished", done)

    async def _finish_failed(
        self,
        pub: Publication,
        exc: GraphError | None,
        message: str,
        code: str | None = None,
        expected: tuple[P, ...] = (P.PUBLISHING, P.UNCERTAIN),
    ) -> None:
        done = await self.repos.publications.transition(
            pub.id,
            list(expected),
            P.FAILED,
            error_code=code
            or (
                str(exc.code)
                if exc is not None and exc.code is not None
                else (exc.kind.upper() if exc else "FAILED")
            ),
            error_subcode=str(exc.subcode) if exc is not None and exc.subcode else None,
            error_message=self.redact(message)[:500],
            error_detail=self.redact(f"{exc.code_label}: {exc.message}") if exc else None,
            error_kind=exc.kind if exc is not None else None,
        )
        if done is None:
            return
        await self.repos.events.log(
            "ig_failed",
            f"Publishing video #{done.media_id} failed: {done.error_code}",
            level="error",
            media_id=done.media_id,
        )
        await self._notify("publication_finished", done)

    async def _fail_before_publish(
        self,
        pub_id: int,
        exc: GraphError | None,
        message: str | None = None,
        code: str | None = None,
    ) -> None:
        if exc is not None and exc.kind == "auth":
            await self._save_state(AUTH_EXPIRED, friendly_error(exc))
        pub = await self.repos.publications.get(pub_id)
        if pub is None:
            return
        text = message or (friendly_error(exc) if exc else "Publishing failed.")
        if pub.pub_status in (P.PREPARING, P.UPLOADING, P.PROCESSING):
            text += " Nothing was published."
        await self._finish_failed(
            pub, exc, text, code, expected=(P.PREPARING, P.UPLOADING, P.PROCESSING)
        )

    async def _notify(self, method: str, pub: Publication) -> None:
        try:
            await getattr(self.observer, method)(pub)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Publication observer %s failed", method)

    # ---- recovery ----------------------------------------------------------------------

    async def reconcile(self, pub_id: int, *, finish: bool = False) -> Publication:
        """Resolve an UNCERTAIN publication by asking Meta about its container.

        ``finish=True`` (an explicit user action) publishes a container that Meta reports
        as FINISHED-but-unpublished. That reuses the same container, so it can't create a
        second post.
        """
        pub = await self.repos.publications.require(pub_id)
        if pub.pub_status != P.UNCERTAIN or self.client is None:
            return pub
        if not pub.container_id:
            await self._finish_failed(pub, None, "No upload was created. Nothing was published.")
            return await self.repos.publications.require(pub_id)
        code = await self._container_code(pub)
        if code == "PUBLISHED":
            await self._mark_published(pub, None)
        elif code in ("ERROR", "EXPIRED"):
            await self._finish_failed(
                pub,
                None,
                f"Instagram reports the upload as {code}: it was not published. "
                "You can publish the video again.",
                code=f"CONTAINER_{code}",
            )
        elif code == "FINISHED" and finish:
            await self._publish(pub.id)
        elif code == "FINISHED":
            await self.repos.publications.update(
                pub.id,
                error_message="Instagram confirms this upload was NOT published yet. "
                "Tap “Finish publishing” to publish this same upload (it can't post twice).",
            )
        else:
            await self.repos.publications.update(
                pub.id,
                error_message="Instagram couldn't confirm the outcome yet"
                + (f" (status {code})" if code else "")
                + ". Check again in a few minutes.",
            )
        return await self.repos.publications.require(pub_id)

    async def resume_interrupted(self) -> int:
        """After a restart: settle publications that were open when the bot stopped.

        Nothing is ever published here. Pre-publish stages are failed (they can't have
        posted anything); a publish that was in flight is reconciled read-only.
        """
        handled = 0
        statuses = [s.value for s in (P.PREPARING, P.UPLOADING, P.PROCESSING, P.PUBLISHING)]
        for pub in await self.repos.publications.list_by_status(
            [*statuses, P.UNCERTAIN.value], limit=100
        ):
            if self.is_running(pub.id):
                continue
            handled += 1
            if pub.pub_status in (P.PREPARING, P.UPLOADING, P.PROCESSING):
                await self._finish_failed(
                    pub,
                    None,
                    "Interrupted by a restart before publication. Nothing was published — "
                    "you can publish again.",
                    code="INTERRUPTED",
                    expected=(P.PREPARING, P.UPLOADING, P.PROCESSING),
                )
                continue
            if pub.pub_status == P.PUBLISHING:
                moved = await self.repos.publications.transition(
                    pub.id,
                    [P.PUBLISHING],
                    P.UNCERTAIN,
                    error_code="INTERRUPTED",
                    error_message="Interrupted by a restart while publishing.",
                )
                if moved is None:
                    continue
            if self.client is not None:
                result = await self.reconcile(pub.id)
                if result.pub_status == P.UNCERTAIN:
                    await self._notify("publication_finished", result)
        if handled:
            log.info("Settled %d interrupted publication(s)", handled)
        return handled

    async def retry(self, pub_id: int, chat_id: int | None) -> Publication:
        pub = await self.repos.publications.require(pub_id)
        if pub.pub_status != P.FAILED:
            raise PublishError("Only failed publications can be retried.")
        return await self.start(pub.media_id, chat_id)


class _Superseded(Exception):
    """The publication row changed under us (e.g. settled elsewhere); stop quietly."""


_SLACK = timedelta(minutes=5)


def _parse_meta_time(value: str | None) -> datetime | None:
    """Meta timestamps look like 2026-12-02T10:00:00+0000."""
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S%z")
    except ValueError:
        return from_iso(value)


__all__ = [
    "AUTH_EXPIRED",
    "CONNECTED",
    "CONNECTION_LABELS",
    "NOT_CONFIGURED",
    "UNAVAILABLE",
    "UNVERIFIED",
    "VERIFIED",
    "ConnectionStatus",
    "PublishError",
    "PublishPlan",
    "PublishingService",
    "caption_problems",
    "reels_problems",
]
