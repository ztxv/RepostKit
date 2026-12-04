"""Mini App API endpoints: a thin, validated layer over the existing services.

No business rule lives here: lifecycle changes go through ``MediaActions`` / ``QueueService``
(the same code the bot uses), downloads through ``DownloadService``, captions through
``CaptionService`` and preferences through ``SettingsService``. Every route except
sign-in and the signed file route requires an owner session (see ``server.guard_middleware``).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from aiohttp import web
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app import APP_NAME, TAGLINE, __version__
from app.database.models import (
    ACTIVE_JOB_STATUSES,
    InvalidTransition,
    JobStatus,
    MediaItem,
    MediaStatus,
)
from app.database.repositories import ACTIVE_LIBRARY_STATUSES, NotFound
from app.downloaders import PLATFORM_NAMES, UnsafeUrl, UnsupportedUrl, platform_name
from app.downloaders.x import status_url
from app.services.actions import BULK_ACTIONS, ActionError
from app.services.automation import AUTO_ORIGINS
from app.services.captions import (
    VARIABLES,
    CaptionContext,
    CaptionError,
    check_template,
    render_template,
)
from app.services.diagnostics import FAIL, OK, WARN
from app.services.publishing import PublishError
from app.services.settings import (
    AUTO_CAPTION_LABELS,
    AUTOMATION_MODE_LABELS,
    CAPTION_MODE_LABELS,
    CARD_CLEANUP_CHOICES,
    COMMON_TIMEZONES,
    CONCURRENCY_CHOICES,
    DELAY_PRESETS,
    INTERFACE_LABELS,
    INTERVAL_PRESETS,
    LIBRARY_VIEWS,
    MISSED_POLICY_LABELS,
    NOTIFICATION_EVENTS,
    PREVIEW_LABELS,
    QUALITY_LABELS,
    RETENTION_CHOICES,
    TEMP_MESSAGE_CHOICES,
    THEME_CHOICES,
    THEME_FAMILY_LABELS,
    UPCOMING_LEAD_CHOICES,
    VIDEO_SAVE_LABELS,
    AppSettings,
    duration_label,
    validate_setting,
)
from app.services.storage import RETENTION_ELIGIBLE, StorageError
from app.utils.timeutil import from_iso, now_iso, parse_when, utcnow
from app.web.auth import AuthError, verify_init_data
from app.web.delivery import DeliveryRateLimited
from app.web.serialize import (
    event_dict,
    job_dict,
    media_detail,
    media_summary,
    platforms,
    publication_dict,
    schedule_dict,
)
from app.web.server import ApiError, WebContext, get_ctx, get_session, json_response

log = logging.getLogger(__name__)
routes = web.RouteTableDef()

MAX_ID = 2**53


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_max_length=8000)


async def read_body[M: Body](request: web.Request, model: type[M]) -> M:
    if not request.can_read_body:
        return model.model_validate({})
    try:
        data = await request.json()
    except ValueError:
        raise ApiError(400, "invalid_json", "Request body must be JSON.") from None
    if not isinstance(data, dict):
        raise ApiError(400, "invalid_json", "Request body must be a JSON object.")
    return model.model_validate(data)


def int_param(request: web.Request, name: str) -> int:
    raw = request.match_info.get(name, "")
    if not raw.isdigit() or len(raw) > 15 or int(raw) <= 0 or int(raw) > MAX_ID:
        raise ApiError(404, "not_found", "That item no longer exists.")
    return int(raw)


def query_int(request: web.Request, name: str, default: int, lo: int, hi: int) -> int:
    raw = request.query.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ApiError(422, "invalid_request", f"{name} must be a number") from None
    return max(lo, min(hi, value))


async def load_item(ctx: WebContext, media_id: int) -> MediaItem:
    item = await ctx.app.repos.media.get(media_id)
    if item is None:
        raise ApiError(404, "not_found", "That video no longer exists.")
    return item


def file_exists(ctx: WebContext, rel: str | None) -> bool:
    if not rel:
        return False
    try:
        return ctx.app.storage.resolve(rel).is_file()
    except StorageError:
        return False


async def detail(ctx: WebContext, item: MediaItem) -> dict[str, Any]:
    pubs = ctx.app.repos.publications
    return media_detail(
        item,
        ctx.signer,
        publishing_open=await pubs.open_for(item.id) is not None,
        publication=await pubs.latest_for(item.id),
        instagram_configured=ctx.app.publishing.configured,
        preview_available=not item.files_deleted and file_exists(ctx, item.preview_path),
        original_available=not item.files_deleted and file_exists(ctx, item.original_path),
        schedule=await ctx.app.repos.schedules.open_for(item.id),
        automation_paused=ctx.app.automation.paused,
    )


def require_presenter(ctx: WebContext) -> Any:
    presenter = ctx.presenter
    if presenter is None:
        raise ApiError(
            503,
            "telegram_unavailable",
            "Telegram delivery isn't available (the bot isn't running in this process).",
        )
    return presenter


# ---- auth & bootstrap --------------------------------------------------------------------


class SessionBody(Body):
    init_data: str = Field(min_length=1, max_length=8192)


@routes.get("/api/health")
async def health(request: web.Request) -> web.Response:
    return json_response({"ok": True})


@routes.post("/api/auth/session")
async def create_session(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    body = await read_body(request, SessionBody)
    try:
        data = verify_init_data(body.init_data, ctx.bot_token)
    except AuthError as exc:
        log.info("Mini App sign-in rejected: %s", exc.code)
        raise ApiError(401, exc.code, exc.message) from None
    if data.user.id not in ctx.owner_ids:
        log.warning("Mini App sign-in refused for unauthorised user %s", data.user.id)
        raise ApiError(
            403,
            "forbidden",
            "This RepostKit is private. Your Telegram account isn't on its owner list.",
        )
    session = ctx.sessions.create(data.user)
    return json_response(
        {
            "token": session.token,
            "expires_at": datetime.fromtimestamp(session.expires_at, UTC).isoformat(),
            "user": {"id": data.user.id, "first_name": data.user.first_name},
            "start_param": data.start_param,
        }
    )


@routes.delete("/api/auth/session")
async def delete_session(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    ctx.sessions.revoke(get_session(request).token)
    return json_response({"ok": True})


def ui_settings(s: AppSettings) -> dict[str, Any]:
    return {
        "interface_mode": s.interface_mode,
        "theme": s.theme,
        "theme_family": s.theme_family,
        "reduced_motion": s.reduced_motion,
        "library_view": s.library_view,
        "timezone": s.timezone,
        "video_save_method": s.video_save_method,
    }


@routes.get("/api/bootstrap")
async def bootstrap(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    session = get_session(request)
    app = ctx.app
    return json_response(
        {
            "app": {"name": APP_NAME, "tagline": TAGLINE, "version": __version__},
            "user": {"id": session.user_id, "first_name": session.first_name},
            "settings": ui_settings(app.settings.current),
            "platforms": platforms(app.parser),
            "bot_username": ctx.bot_username,
            "instagram": {"configured": app.publishing.configured},
            "features": {
                "telegram_delivery": ctx.presenter is not None,
                "ffmpeg": bool(app.media_tools.ffmpeg),
            },
        }
    )


@routes.get("/api/sync")
async def sync(request: web.Request) -> web.Response:
    """A tiny revision number; the Mini App refreshes visible data when it changes."""
    ctx = get_ctx(request)
    changes = await ctx.app.repos.db.change_counter()
    active = await ctx.app.repos.jobs.count_by_status([s.value for s in ACTIVE_JOB_STATUSES])
    return json_response(
        {
            "rev": f"{changes}.{ctx.progress.version}",
            "active_jobs": active,
            "server_time": utcnow().isoformat(),
        }
    )


# ---- dashboard ---------------------------------------------------------------------------


@routes.get("/api/dashboard")
async def dashboard(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    app = ctx.app
    repos = app.repos
    counts = await repos.media.counts_by_status()
    active_jobs = await repos.jobs.active()
    failed = await repos.jobs.count_by_status([JobStatus.FAILED.value])
    recent = await repos.media.list(statuses=[s.value for s in ACTIVE_LIBRARY_STATUSES], limit=10)
    queue = await repos.media.queue(limit=200)
    scheduled = sorted(
        (i for i in queue if i.scheduled_at and not i.reminded_at),
        key=lambda i: i.scheduled_at or "",
    )
    next_up = scheduled[0] if scheduled else (queue[0] if queue else None)
    notes = []
    if not app.media_tools.can_transcode or not app.media_tools.can_probe:
        notes.append("FFmpeg/FFprobe missing — previews and validation are limited.")
    usage = app.storage.usage()
    return json_response(
        {
            "system": {"status": "degraded" if notes else "ok", "notes": notes},
            "counts": {
                "pending": counts["PENDING_REVIEW"],
                "approved": counts["APPROVED"],
                "queued": counts["QUEUED"],
                "published": counts["MARKED_PUBLISHED"],
                "rejected": counts["REJECTED"],
                "library": sum(counts[s.value] for s in ACTIVE_LIBRARY_STATUSES),
                "saved": await repos.media.count_saved(),
                "failed_jobs": failed,
                "active_jobs": len(active_jobs),
            },
            "storage": {"media_bytes": usage.media_total, "free_bytes": usage.free},
            "active_jobs": [job_dict(j, ctx.progress) for j in active_jobs[:5]],
            "recent": [media_summary(i, ctx.signer) for i in recent],
            "next_up": media_summary(next_up, ctx.signer) if next_up else None,
            "instagram": {"configured": app.publishing.configured},
            "automation": await automation_brief(ctx),
        }
    )


async def automation_brief(ctx: WebContext) -> dict[str, Any]:
    """Compact automation state for the Home screen (V2.4)."""
    app = ctx.app
    s = app.settings.current
    nxt = await app.repos.schedules.next_scheduled()
    item = await app.repos.media.get(nxt.media_id) if nxt else None
    return {
        "mode": s.automation_mode,
        "mode_label": AUTOMATION_MODE_LABELS[s.automation_mode],
        "paused": s.automation_paused,
        "attention": await app.repos.schedules.count_by_status(["HELD", "UNCERTAIN", "FAILED"]),
        "next": {
            "schedule_id": nxt.id,
            "at": nxt.scheduled_at,
            "item": media_summary(item, ctx.signer),
        }
        if nxt and item
        else None,
    }


# ---- media library -----------------------------------------------------------------------

LIB_STATUS: dict[str, tuple[list[str] | None, bool | None]] = {
    "active": ([s.value for s in ACTIVE_LIBRARY_STATUSES], None),
    "pending": (["PENDING_REVIEW"], None),
    "approved": (["APPROVED"], None),
    "queued": (["QUEUED"], None),
    "published": (["MARKED_PUBLISHED"], None),
    "rejected": (["REJECTED"], None),
    "discarded": (["DISCARDED"], None),
    "saved": ([s.value for s in MediaStatus if s != MediaStatus.DISCARDED], True),
}


@routes.get("/api/media")
async def list_media(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    q = request.query
    status = q.get("status", "active")
    if status not in LIB_STATUS:
        raise ApiError(422, "invalid_request", "unknown status filter")
    platform = q.get("platform", "all")
    if platform != "all" and platform not in PLATFORM_NAMES:
        raise ApiError(422, "invalid_request", "unknown platform")
    search = " ".join(q.get("q", "").split())[:100] or None
    sort = q.get("sort", "new")
    if sort not in ("new", "old"):
        raise ApiError(422, "invalid_request", "sort must be new or old")
    limit = query_int(request, "limit", 24, 1, 60)
    offset = query_int(request, "offset", 0, 0, 1_000_000)
    statuses, saved = LIB_STATUS[status]
    plat = None if platform == "all" else platform
    repo = ctx.app.repos.media
    items = await repo.list(
        statuses=statuses,
        platform=plat,
        saved=saved,
        newest_first=sort == "new",
        limit=limit,
        offset=offset,
        search=search,
    )
    total = await repo.count(statuses=statuses, platform=plat, saved=saved, search=search)
    next_offset = offset + len(items) if offset + len(items) < total else None
    return json_response(
        {
            "items": [media_summary(i, ctx.signer) for i in items],
            "total": total,
            "offset": offset,
            "limit": limit,
            "next_offset": next_offset,
        }
    )


@routes.get("/api/media/{id}")
async def get_media(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    item = await load_item(ctx, int_param(request, "id"))
    return json_response(await detail(ctx, item))


class ActionBody(Body):
    action: str = Field(min_length=1, max_length=32)


@routes.post("/api/media/{id}/action")
async def media_action(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    media_id = int_param(request, "id")
    body = await read_body(request, ActionBody)
    await load_item(ctx, media_id)
    item = await ctx.actions.perform(media_id, body.action)  # type: ignore[union-attr]
    return json_response(await detail(ctx, item))


class BulkBody(Body):
    ids: list[int] = Field(min_length=1, max_length=100)
    action: str

    @field_validator("ids")
    @classmethod
    def _ids(cls, value: list[int]) -> list[int]:
        if any(i <= 0 or i > MAX_ID for i in value):
            raise ValueError("invalid id")
        return list(dict.fromkeys(value))

    @field_validator("action")
    @classmethod
    def _action(cls, value: str) -> str:
        if value not in BULK_ACTIONS:
            raise ValueError(f"must be one of {', '.join(sorted(BULK_ACTIONS))}")
        return value


@routes.post("/api/media/bulk")
async def media_bulk(request: web.Request) -> web.Response:
    """Apply one action to several videos. Each item succeeds or fails on its own."""
    ctx = get_ctx(request)
    body = await read_body(request, BulkBody)
    results = []
    for media_id in body.ids:
        try:
            item = await ctx.actions.perform(media_id, body.action)  # type: ignore[union-attr]
            results.append({"id": media_id, "ok": True, "status": item.status})
        except ActionError as exc:
            results.append({"id": media_id, "ok": False, "error": exc.message})
        except InvalidTransition:
            results.append(
                {"id": media_id, "ok": False, "error": "not available for its current status"}
            )
        except NotFound:
            results.append({"id": media_id, "ok": False, "error": "no longer exists"})
        except ValueError as exc:
            results.append({"id": media_id, "ok": False, "error": str(exc)})
    done = sum(1 for r in results if r["ok"])
    return json_response({"results": results, "succeeded": done, "failed": len(results) - done})


class CaptionBody(Body):
    caption: str = Field(max_length=4000)


@routes.put("/api/media/{id}/caption")
async def set_caption(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    media_id = int_param(request, "id")
    body = await read_body(request, CaptionBody)
    await load_item(ctx, media_id)
    item = await ctx.app.captions.set_custom(media_id, body.caption)
    return json_response(await detail(ctx, item))


class ApplyBody(Body):
    preset_id: int | None = None
    group_id: int | None = None
    source: Literal["original", "clear"] | None = None


@routes.post("/api/media/{id}/caption/apply")
async def apply_caption(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    media_id = int_param(request, "id")
    body = await read_body(request, ApplyBody)
    await load_item(ctx, media_id)
    captions = ctx.app.captions
    chosen = [v for v in (body.preset_id, body.group_id, body.source) if v is not None]
    if len(chosen) != 1:
        raise ApiError(422, "invalid_request", "choose exactly one of preset, hashtags or source")
    if body.preset_id is not None:
        item = await captions.apply_preset(media_id, body.preset_id)
    elif body.group_id is not None:
        item = await captions.add_hashtags(media_id, body.group_id)
    elif body.source == "original":
        item = await captions.use_original(media_id)
    else:
        item = await captions.clear(media_id)
    return json_response(await detail(ctx, item))


class SendBody(Body):
    what: Literal["video", "caption"] = "video"
    # Explicitly send the same video again within the duplicate-tap cooldown.
    again: bool = False


# How long POST /send waits for a quick delivery before answering "still sending".
DELIVERY_WAIT_SECONDS = 8.0


@routes.post("/api/media/{id}/send")
async def send_to_telegram(request: web.Request) -> web.Response:
    """Deliver the video (or its caption) to the owner's own Telegram chat via the bot.

    The destination is always the authenticated owner's user ID (the bot's private chat
    with them) — never a client-supplied chat. Videos are delivered as native Telegram
    media through the same code path as the classic dashboard's "Get original".
    """
    ctx = get_ctx(request)
    session = get_session(request)
    media_id = int_param(request, "id")
    body = await read_body(request, SendBody)
    item = await load_item(ctx, media_id)
    presenter = require_presenter(ctx)
    if body.what == "caption":
        if not await presenter.send_caption(session.user_id, item):
            raise ApiError(400, "no_caption", "This video has no caption yet.")
        return json_response({"message": "Caption sent to your Telegram chat."})
    if item.media_status == MediaStatus.DISCARDED or item.files_deleted:
        raise ApiError(410, "gone", "This video's files were deleted.")
    if not file_exists(ctx, item.original_path):
        raise ApiError(404, "missing_file", "The video file is missing from storage.")

    async def deliver() -> Any:
        # Re-read the item so file IDs cached by an earlier delivery are reused.
        fresh = await ctx.app.repos.media.get(media_id)
        return await presenter.deliver_video(session.user_id, fresh or item, explain_failures=False)

    try:
        state = ctx.deliveries.start(session.user_id, media_id, deliver, again=body.again)
    except DeliveryRateLimited:
        raise ApiError(
            429, "rate_limited", "Too many videos sent in a minute. Wait a moment."
        ) from None
    await ctx.deliveries.wait(state, DELIVERY_WAIT_SECONDS)
    payload = state.as_dict()
    state.repeat = False
    return json_response(payload, 200 if state.done else 202)


@routes.get("/api/media/{id}/send")
async def delivery_status(request: web.Request) -> web.Response:
    """State of the latest Telegram delivery of this video (for polling while sending)."""
    ctx = get_ctx(request)
    session = get_session(request)
    media_id = int_param(request, "id")
    state = ctx.deliveries.get(session.user_id, media_id)
    if state is None:
        return json_response({"media_id": media_id, "status": "idle"})
    return json_response(state.as_dict())


class MoreBody(Body):
    n: int = Field(ge=2, le=20)


@routes.post("/api/media/{id}/collect-more")
async def collect_more(request: web.Request) -> web.Response:
    """Collect video number ``n`` of the same X post (mirrors the bot's ➕ Video n buttons)."""
    ctx = get_ctx(request)
    media_id = int_param(request, "id")
    body = await read_body(request, MoreBody)
    item = await load_item(ctx, media_id)
    if item.platform != "x" or not item.source_id or "/" in item.source_id:
        raise ApiError(400, "not_available", "Not available for this video.")
    if body.n > max(item.media_count or 0, 2):
        raise ApiError(400, "not_available", "That video number isn't in this post.")
    try:
        link = ctx.app.parser.parse(status_url(item.source_id, item.creator, body.n))
    except (UnsupportedUrl, UnsafeUrl) as exc:
        raise ApiError(400, "unsupported", str(exc)) from None
    in_flight = await ctx.app.downloads.find_in_flight(link)
    if in_flight is not None:
        return json_response({"job": job_dict(in_flight, ctx.progress), "already_running": True})
    job = await ctx.app.downloads.submit(link, None)
    ctx.app.downloads.start(job.id)
    return json_response({"job": job_dict(job, ctx.progress), "already_running": False}, 201)


# ---- files (signed URLs) -----------------------------------------------------------------

CONTENT_TYPES = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    # QuickTime files from the platforms are H.264/AAC; browsers play them as MP4.
    ".mov": "video/mp4",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}


@routes.get("/api/files/{id}/{variant}")
async def media_file(request: web.Request) -> web.StreamResponse:
    ctx = get_ctx(request)
    media_id = int_param(request, "id")
    variant = request.match_info["variant"]
    download = request.query.get("d") == "1"
    if not ctx.signer.verify(
        media_id, variant, request.query.get("e"), request.query.get("s"), download
    ):
        raise ApiError(403, "forbidden", "This media link has expired. Refresh and try again.")
    item = await load_item(ctx, media_id)
    if item.files_deleted or item.media_status == MediaStatus.DISCARDED:
        raise ApiError(410, "gone", "This video's files were deleted.")
    path: Path | None = None
    if variant == "poster":
        path = await ctx.posters.get(item)  # type: ignore[union-attr]
        rel = None if path else item.thumbnail_path
    else:
        rel = {
            "thumb": item.thumbnail_path,
            "original": item.original_path,
            "preview": item.preview_path,
        }[variant]
    if path is None:
        if not rel:
            raise ApiError(404, "not_found", "This file isn't available.")
        try:
            path = ctx.app.storage.resolve(rel)
        except StorageError:
            log.error("Refusing unsafe stored path for media %s", media_id)
            raise ApiError(404, "not_found", "This file isn't available.") from None
    if not path.is_file():
        raise ApiError(404, "not_found", "The file is missing from storage.")
    suffix = path.suffix.lower()
    headers = {
        "Content-Type": CONTENT_TYPES.get(suffix, "application/octet-stream"),
        # Private: never stored by shared caches/proxies; URLs expire within the hour anyway.
        "Cache-Control": "private, max-age=1800"
        if variant in ("thumb", "poster")
        else "private, max-age=600",
    }
    if download:
        headers["Content-Disposition"] = (
            f'attachment; filename="repostkit-{media_id}-{variant}{suffix}"'
        )
    else:
        headers["Content-Disposition"] = "inline"
    return web.FileResponse(path, headers=headers)


# ---- publishing (existing Instagram integration) -----------------------------------------


@routes.get("/api/media/{id}/publish")
async def publish_info(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    item = await load_item(ctx, int_param(request, "id"))
    pub_service = ctx.app.publishing
    status = await pub_service.connection_status()
    plan = pub_service.plan(item) if pub_service.configured else None
    latest = await ctx.app.repos.publications.latest_for(item.id)
    return json_response(
        {
            "configured": pub_service.configured,
            "connection": {
                "state": status.state,
                "label": status.label.split(" ", 1)[1],
                "detail": status.detail,
                "account_name": status.account_name,
                "warnings": status.warnings,
            },
            "plan": {
                "ok": plan.ok,
                "variant": plan.variant,
                "problems": plan.problems,
                "warnings": plan.warnings,
            }
            if plan
            else None,
            "caption": item.caption,
            "publication": publication_dict(latest),
        }
    )


@routes.post("/api/media/{id}/publish")
async def publish(request: web.Request) -> web.Response:
    """Start a user-confirmed Instagram publication. Success is reported only by the backend."""
    ctx = get_ctx(request)
    media_id = int_param(request, "id")
    await load_item(ctx, media_id)
    try:
        pub = await ctx.app.publishing.start(media_id, None)
    except PublishError as exc:
        raise ApiError(400, exc.code.lower(), exc.message) from None
    return json_response({"publication": publication_dict(pub)}, 202)


class ReconcileBody(Body):
    finish: bool = False


@routes.post("/api/publications/{id}/reconcile")
async def reconcile(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    pub_id = int_param(request, "id")
    body = await read_body(request, ReconcileBody)
    pub = await ctx.app.publishing.reconcile(pub_id, finish=body.finish)
    return json_response({"publication": publication_dict(pub)})


# ---- publishing automation (V2.4) --------------------------------------------------------
# Every change goes through AutomationService (the same code the classic dashboard uses).


async def automation_payload(ctx: WebContext) -> dict[str, Any]:
    auto = ctx.app.automation
    s = ctx.app.settings.current
    presets = await ctx.app.repos.presets.list()
    return {
        "status": await auto.status(),
        "values": {
            "automation_delay_minutes": s.automation_delay_minutes,
            "automation_interval_minutes": s.automation_interval_minutes,
            "automation_caption": s.automation_caption,
            "automation_preset_id": s.automation_preset_id,
            "automation_missed_policy": s.automation_missed_policy,
            "automation_upcoming_minutes": s.automation_upcoming_minutes,
            "notify_auto_scheduled": s.notify_auto_scheduled,
            "notify_auto_upcoming": s.notify_auto_upcoming,
            "notify_auto_missed": s.notify_auto_missed,
            "notify_publish_success": s.notify_publish_success,
            "notify_publish_failed": s.notify_publish_failed,
        },
        "options": {
            "modes": [{"value": k, "label": v} for k, v in AUTOMATION_MODE_LABELS.items()],
            "delays": [{"value": m, "label": duration_label(m)} for m in DELAY_PRESETS],
            "intervals": [
                {"value": m, "label": "Off" if m == 0 else duration_label(m)}
                for m in INTERVAL_PRESETS
            ],
            "captions": [{"value": k, "label": v} for k, v in AUTO_CAPTION_LABELS.items()],
            "presets": [{"value": p.id, "label": p.name} for p in presets],
            "missed": [{"value": k, "label": v} for k, v in MISSED_POLICY_LABELS.items()],
            "upcoming": [
                {"value": m, "label": "Off" if m == 0 else f"{m} min before"}
                for m in UPCOMING_LEAD_CHOICES
            ],
        },
        "summaries": {mode: await auto.activation_summary(mode) for mode in ("instant", "delayed")},
        "pending_auto": sum(
            1
            for sc in await ctx.app.repos.schedules.list_by_status(["SCHEDULED", "PAUSED", "HELD"])
            if sc.origin in AUTO_ORIGINS
        ),
    }


@routes.get("/api/automation")
async def get_automation(request: web.Request) -> web.Response:
    return json_response(await automation_payload(get_ctx(request)))


class ModeBody(Body):
    mode: Literal["manual", "instant", "delayed"]
    confirm: bool = False
    cancel_existing: bool = True


@routes.put("/api/automation/mode")
async def set_automation_mode(request: web.Request) -> web.Response:
    """Switching to an automatic mode requires ``confirm: true`` (the confirmation dialog)."""
    ctx = get_ctx(request)
    body = await read_body(request, ModeBody)
    result = await ctx.app.automation.set_mode(
        body.mode, confirmed=body.confirm, cancel_existing=body.cancel_existing
    )
    payload = await automation_payload(ctx)
    payload["result"] = result
    return json_response(payload)


@routes.post("/api/automation/pause")
async def pause_automation(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    await ctx.app.automation.pause()
    return json_response(await automation_payload(ctx))


@routes.post("/api/automation/resume")
async def resume_automation(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    result = await ctx.app.automation.resume()
    payload = await automation_payload(ctx)
    payload["result"] = result
    return json_response(payload)


class AutoScheduleBody(Body):
    at: str | None = Field(default=None, max_length=40)
    text: str | None = Field(default=None, max_length=60)
    delay_minutes: int | None = Field(default=None, ge=1, le=366 * 24 * 60)
    preview: bool = False


@routes.post("/api/media/{id}/auto-schedule")
async def auto_schedule(request: web.Request) -> web.Response:
    """Authorize one video for automatic publication. With ``preview`` nothing is created:
    the response is what the confirmation dialog shows (destination, time, caption)."""
    ctx = get_ctx(request)
    media_id = int_param(request, "id")
    body = await read_body(request, AutoScheduleBody)
    item = await load_item(ctx, media_id)
    when = parse_time_body(body.text, body.at, body.delay_minutes, ctx.app.settings.current.tz)
    if when is None:
        raise ApiError(422, "invalid_time", "Choose when to publish.")
    if body.preview:
        _acct, name, _state = await ctx.app.automation.destination()
        return json_response(
            {
                "at": when.isoformat(),
                "account_name": name,
                "configured": ctx.app.publishing.configured,
                "caption": item.caption,
            }
        )
    await ctx.app.automation.schedule_individual(media_id, when)
    return json_response(await detail(ctx, await load_item(ctx, media_id)), 201)


async def load_schedule(ctx: WebContext, schedule_id: int) -> Any:
    sched = await ctx.app.repos.schedules.get(schedule_id)
    if sched is None:
        raise ApiError(404, "not_found", "That schedule no longer exists.")
    return sched


@routes.put("/api/schedules/{id}")
async def reschedule(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    sched = await load_schedule(ctx, int_param(request, "id"))
    body = await read_body(request, AutoScheduleBody)
    when = parse_time_body(body.text, body.at, body.delay_minutes, ctx.app.settings.current.tz)
    if when is None:
        raise ApiError(422, "invalid_time", "Choose when to publish.")
    await ctx.app.automation.reschedule(sched.id, when)
    return json_response(await detail(ctx, await load_item(ctx, sched.media_id)))


@routes.delete("/api/schedules/{id}")
async def cancel_schedule(request: web.Request) -> web.Response:
    """Cancel an automatic publication. The video, caption and favourites are kept."""
    ctx = get_ctx(request)
    sched = await load_schedule(ctx, int_param(request, "id"))
    await ctx.app.automation.cancel(sched.id)
    return json_response(await detail(ctx, await load_item(ctx, sched.media_id)))


@routes.post("/api/schedules/{id}/pause")
async def pause_schedule(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    sched = await load_schedule(ctx, int_param(request, "id"))
    await ctx.app.automation.pause_item(sched.id)
    return json_response(await detail(ctx, await load_item(ctx, sched.media_id)))


@routes.post("/api/schedules/{id}/resume")
async def resume_schedule(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    sched = await load_schedule(ctx, int_param(request, "id"))
    await ctx.app.automation.resume_item(sched.id)
    return json_response(await detail(ctx, await load_item(ctx, sched.media_id)))


# ---- queue -------------------------------------------------------------------------------


@routes.get("/api/queue")
async def get_queue(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    items = await ctx.app.repos.media.queue(limit=500)
    scheds = await ctx.app.repos.schedules.open_by_media(i.id for i in items)
    paused = ctx.app.automation.paused
    pubs = ctx.app.repos.publications
    data = []
    for item in items:
        summary = media_summary(item, ctx.signer)
        summary["caption"] = item.caption
        summary["auto"] = schedule_dict(scheds.get(item.id), item, paused)
        latest = await pubs.latest_for(item.id) if item.id in scheds else None
        summary["publication"] = publication_dict(latest)
        data.append(summary)
    return json_response(
        {
            "items": data,
            "timezone": ctx.app.settings.current.timezone,
            "total": len(data),
            "automation": {
                "mode": ctx.app.settings.current.automation_mode,
                "paused": paused,
                "instagram_configured": ctx.app.publishing.configured,
            },
        }
    )


class MoveBody(Body):
    to: int = Field(ge=1, le=100_000)
    expected: int | None = Field(default=None, ge=1)


@routes.post("/api/queue/{id}/move")
async def move_in_queue(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    media_id = int_param(request, "id")
    body = await read_body(request, MoveBody)
    item = await load_item(ctx, media_id)
    if item.queue_position is None:
        raise ApiError(409, "not_queued", "This video is no longer in the queue.")
    if body.expected is not None and body.expected != item.queue_position:
        raise ApiError(409, "conflict", "The queue changed in the meantime. It has been refreshed.")
    moved = await ctx.app.queue.move(media_id, body.to - item.queue_position)
    return json_response({"id": moved.id, "queue_position": moved.queue_position})


class ScheduleBody(Body):
    at: str | None = Field(default=None, max_length=40)
    text: str | None = Field(default=None, max_length=60)


@routes.put("/api/queue/{id}/schedule")
async def schedule(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    media_id = int_param(request, "id")
    body = await read_body(request, ScheduleBody)
    await load_item(ctx, media_id)
    when = parse_time_body(body.text, body.at, None, ctx.app.settings.current.tz)
    item = await ctx.app.queue.schedule(media_id, when)
    return json_response(await detail(ctx, item))


def parse_time_body(
    text: str | None, at: str | None, delay_minutes: int | None, tz: Any
) -> datetime | None:
    """A time from ``text`` (owner's words, in ``tz``), ``at`` (ISO with zone) or
    ``delay_minutes`` (elapsed time from now). None when nothing was given."""
    when: datetime | None
    if delay_minutes is not None:
        return (utcnow() + timedelta(minutes=delay_minutes)).replace(second=0)
    if text:
        try:
            when = parse_when(text, tz)
        except ValueError as exc:
            raise ApiError(400, "invalid_time", f"Couldn't use that time: {exc}.") from None
    elif at:
        try:
            when = from_iso(at)
        except ValueError:
            raise ApiError(400, "invalid_time", "Invalid date/time.") from None
        if (
            when is None
            or "T" not in at
            or not (at.endswith("Z") or "+" in at[10:] or "-" in at[10:])
        ):
            raise ApiError(400, "invalid_time", "The time must include a time zone.")
        now = utcnow()
        if when <= now:
            raise ApiError(400, "invalid_time", "That time is in the past.")
        if when - now > timedelta(days=366):
            raise ApiError(400, "invalid_time", "Please schedule within the next year.")
    else:
        when = None
    return when


# ---- links & jobs ------------------------------------------------------------------------


class TextBody(Body):
    text: str = Field(min_length=1, max_length=4000)
    force: bool = False


@routes.post("/api/links/inspect")
async def inspect_links(request: web.Request) -> web.Response:
    """Detect supported links in pasted text (no network access, nothing is created)."""
    ctx = get_ctx(request)
    body = await read_body(request, TextBody)
    links, rejected = ctx.app.parser.parse_message(body.text)
    result = []
    for link in links:
        existing = None
        if not link.needs_resolution and ctx.app.settings.current.duplicate_detection:
            existing = await ctx.app.repos.media.find_duplicate(
                link.platform, link.source_id, link.canonical_url
            )
        in_flight = await ctx.app.downloads.find_in_flight(link)
        result.append(
            {
                "platform": link.platform,
                "platform_name": platform_name(link.platform),
                "url": link.original_url,
                "needs_resolution": link.needs_resolution,
                "unavailable": ctx.app.parser.adapter_for(link.platform).unavailable_reason(),
                "duplicate": media_summary(existing, ctx.signer) if existing else None,
                "in_flight_job": in_flight.id if in_flight else None,
            }
        )
    return json_response({"links": result, "rejected": rejected[:5]})


@routes.post("/api/jobs")
async def submit_jobs(request: web.Request) -> web.Response:
    """Collect every supported link in the text — the same pipeline as sharing to the bot."""
    ctx = get_ctx(request)
    body = await read_body(request, TextBody)
    links, rejected = ctx.app.parser.parse_message(body.text)
    if not links:
        raise ApiError(
            400,
            "no_link",
            "No supported link found. Paste a TikTok, Instagram or X (Twitter) video link.",
            rejected=rejected[:5],
        )
    unavailable: list[dict[str, str]] = []
    for link in list(links):
        reason = ctx.app.parser.adapter_for(link.platform).unavailable_reason()
        if reason:
            links.remove(link)
            unavailable.append(
                {"url": link.original_url, "platform": link.platform, "reason": reason}
            )
    if not links:
        raise ApiError(400, "platform_unavailable", unavailable[0]["reason"])
    jobs, skipped = [], []
    for link in links:
        in_flight = await ctx.app.downloads.find_in_flight(link)
        if in_flight is not None:
            skipped.append({"url": link.original_url, "job_id": in_flight.id})
            continue
        job = await ctx.app.downloads.submit(link, None, force=body.force)
        ctx.app.downloads.start(job.id)
        jobs.append(job_dict(job, ctx.progress))
    return json_response(
        {"jobs": jobs, "skipped": skipped, "rejected": rejected[:5], "unavailable": unavailable},
        201,
    )


@routes.get("/api/activity")
async def activity(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    repos = ctx.app.repos
    page = query_int(request, "events_page", 0, 0, 200)
    cleared = ctx.app.settings.current.activity_cleared_at
    active = await repos.jobs.active()
    recent = await repos.jobs.list_by_status(
        [JobStatus.FAILED.value, JobStatus.DUPLICATE.value, JobStatus.DONE.value],
        limit=30,
        updated_after=cleared,
    )
    events = await repos.events.recent(40, offset=page * 40, after=cleared)
    return json_response(
        {
            "active": [job_dict(j, ctx.progress) for j in active],
            "recent": [job_dict(j, ctx.progress) for j in recent],
            "failed_count": await repos.jobs.count_by_status([JobStatus.FAILED.value]),
            "events": [event_dict(e) for e in events],
            "events_page": page,
            "events_more": len(events) == 40,
        }
    )


@routes.get("/api/jobs/{id}")
async def get_job(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    job = await ctx.app.repos.jobs.get(int_param(request, "id"))
    if job is None:
        raise ApiError(404, "not_found", "That job no longer exists.")
    data = job_dict(job, ctx.progress)
    # Already redacted when stored; only the tail is shown, behind a disclosure in the UI.
    lines = (job.error_detail or "").splitlines()
    data["error_detail"] = "\n".join(lines[-30:]) or None
    return json_response(data)


class RetryBody(Body):
    force: bool = False


@routes.post("/api/jobs/{id}/retry")
async def retry_job(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    job_id = int_param(request, "id")
    body = await read_body(request, RetryBody)
    if not await ctx.app.downloads.retry(job_id, force=True if body.force else None):
        raise ApiError(409, "not_retryable", "This job can't be retried right now.")
    job = await ctx.app.repos.jobs.require(job_id)
    return json_response(job_dict(job, ctx.progress))


@routes.post("/api/jobs/{id}/dismiss")
async def dismiss_job(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    job_id = int_param(request, "id")
    if not await ctx.app.downloads.dismiss(job_id):
        raise ApiError(409, "not_dismissable", "Active jobs can't be dismissed.")
    return json_response({"ok": True})


# V2.3 activity management. These only change job status (FAILED/DUPLICATE -> DISMISSED),
# remove log entries or hide old entries; media, captions, favourites, the queue,
# publications and active jobs are never touched.


@routes.post("/api/activity/dismiss-all")
async def dismiss_all_jobs(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    return json_response({"dismissed": await ctx.app.downloads.dismiss_all()})


@routes.post("/api/activity/clear")
async def clear_activity(request: web.Request) -> web.Response:
    """Dismiss all failures and hide every finished job and log entry up to now."""
    ctx = get_ctx(request)
    dismissed = await ctx.app.repos.jobs.dismiss_finished()
    cleared_at = now_iso()
    await ctx.app.settings.update(activity_cleared_at=cleared_at)
    return json_response({"dismissed": dismissed, "cleared_at": cleared_at})


@routes.delete("/api/events/{id}")
async def dismiss_event(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    if not await ctx.app.repos.events.delete(int_param(request, "id")):
        raise ApiError(404, "not_found", "That entry no longer exists.")
    return json_response({"ok": True})


# ---- captions ----------------------------------------------------------------------------

SAMPLE_CONTEXT = CaptionContext(
    "creator_name",
    "tiktok",
    "https://www.tiktok.com/@creator_name/video/7000000000000000000",
    "Original caption from the platform",
)


@routes.get("/api/captions")
async def get_captions(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    app = ctx.app
    s = app.settings.current
    presets = await app.repos.presets.list()
    groups = await app.repos.hashtags.list()
    return json_response(
        {
            "presets": [
                {
                    "id": p.id,
                    "name": p.name,
                    "template": p.template,
                    "is_default": p.id == s.default_preset_id,
                }
                for p in presets
            ],
            "groups": [
                {
                    "id": g.id,
                    "name": g.name,
                    "tags": g.tags,
                    "is_default": g.id == s.default_hashtag_group_id,
                }
                for g in groups
            ],
            "caption_mode": s.caption_mode,
            "caption_modes": [{"key": k, "label": v} for k, v in CAPTION_MODE_LABELS.items()],
            "variables": list(VARIABLES),
        }
    )


class PresetBody(Body):
    name: str | None = Field(default=None, max_length=100)
    template: str | None = Field(default=None, max_length=4000)


class GroupBody(Body):
    name: str | None = Field(default=None, max_length=100)
    tags: str | None = Field(default=None, max_length=4000)


def preset_dict(p: Any, default_id: int | None) -> dict[str, Any]:
    return {"id": p.id, "name": p.name, "template": p.template, "is_default": p.id == default_id}


def group_dict(g: Any, default_id: int | None) -> dict[str, Any]:
    return {"id": g.id, "name": g.name, "tags": g.tags, "is_default": g.id == default_id}


@routes.post("/api/captions/presets")
async def create_preset(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    body = await read_body(request, PresetBody)
    if body.name is None or body.template is None:
        raise ApiError(422, "invalid_request", "name and template are required")
    preset = await ctx.app.captions.create_preset(body.name, body.template)
    return json_response(preset_dict(preset, ctx.app.settings.current.default_preset_id), 201)


@routes.patch("/api/captions/presets/{id}")
async def edit_preset(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    preset_id = int_param(request, "id")
    body = await read_body(request, PresetBody)
    preset = await ctx.app.captions.edit_preset(preset_id, name=body.name, template=body.template)
    return json_response(preset_dict(preset, ctx.app.settings.current.default_preset_id))


@routes.delete("/api/captions/presets/{id}")
async def delete_preset(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    await ctx.app.captions.delete_preset(int_param(request, "id"))
    return json_response({"ok": True})


@routes.post("/api/captions/groups")
async def create_group(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    body = await read_body(request, GroupBody)
    if body.name is None or body.tags is None:
        raise ApiError(422, "invalid_request", "name and tags are required")
    group = await ctx.app.captions.create_group(body.name, body.tags)
    return json_response(group_dict(group, ctx.app.settings.current.default_hashtag_group_id), 201)


@routes.patch("/api/captions/groups/{id}")
async def edit_group(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    group_id = int_param(request, "id")
    body = await read_body(request, GroupBody)
    group = await ctx.app.captions.edit_group(group_id, name=body.name, tags=body.tags)
    return json_response(group_dict(group, ctx.app.settings.current.default_hashtag_group_id))


@routes.delete("/api/captions/groups/{id}")
async def delete_group(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    await ctx.app.captions.delete_group(int_param(request, "id"))
    return json_response({"ok": True})


class DefaultsBody(Body):
    default_preset_id: int | None = None
    default_hashtag_group_id: int | None = None
    caption_mode: str | None = None


@routes.put("/api/captions/defaults")
async def caption_defaults(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    body = await read_body(request, DefaultsBody)
    captions = ctx.app.captions
    fields = body.model_fields_set
    if "default_preset_id" in fields:
        await captions.set_default_preset(body.default_preset_id)
    if "default_hashtag_group_id" in fields:
        await captions.set_default_group(body.default_hashtag_group_id)
    if "caption_mode" in fields and body.caption_mode is not None:
        try:
            await ctx.app.settings.update(caption_mode=body.caption_mode)
        except ValueError as exc:
            raise ApiError(422, "invalid_request", str(exc)) from None
    return await get_captions(request)


class PreviewBody(Body):
    template: str = Field(max_length=4000)
    media_id: int | None = None


@routes.post("/api/captions/preview")
async def preview_caption(request: web.Request) -> web.Response:
    """Render a template with a real video's metadata, or with clearly labelled sample data."""
    ctx = get_ctx(request)
    body = await read_body(request, PreviewBody)
    try:
        template = check_template(body.template)
    except CaptionError:
        return json_response({"rendered": "", "source": "empty", "length": 0})
    item = None
    if body.media_id is not None:
        item = await ctx.app.repos.media.get(body.media_id)
    if item is None:
        recent = await ctx.app.repos.media.list(limit=1)
        item = recent[0] if recent else None
    if item is not None:
        rendered = render_template(template, CaptionContext.from_item(item))
        source = {"kind": "video", "media_id": item.id}
    else:
        rendered = render_template(template, SAMPLE_CONTEXT)
        source = {"kind": "sample", "media_id": None}
    return json_response({"rendered": rendered, "source": source, "length": len(rendered)})


# ---- settings ----------------------------------------------------------------------------

MODE_LABELS = {"notify": "Notify", "silent": "Silent", "off": "Off"}
EDITABLE_SETTINGS = (
    "download_quality",
    "preview_quality",
    "caption_mode",
    "timezone",
    "duplicate_detection",
    "reminders_enabled",
    "error_notifications",
    "retention_days",
    "auto_cleanup",
    "max_concurrent_downloads",
    *NOTIFICATION_EVENTS.keys(),
    "temp_message_minutes",
    "card_cleanup_hours",
    "delete_link_messages",
    "replace_dashboard",
    "interface_mode",
    "theme",
    "theme_family",
    "reduced_motion",
    "library_view",
    "video_save_method",
    # V2.4 automation preferences (mode and pause have their own confirmed endpoints)
    "automation_delay_minutes",
    "automation_interval_minutes",
    "automation_caption",
    "automation_preset_id",
    "automation_missed_policy",
    "automation_upcoming_minutes",
)


def settings_payload(ctx: WebContext) -> dict[str, Any]:
    s = ctx.app.settings.current
    values = {key: getattr(s, key) for key in EDITABLE_SETTINGS}

    def opts(pairs: Any) -> list[dict[str, Any]]:
        return [{"value": v, "label": label} for v, label in pairs]

    return {
        "values": values,
        "options": {
            "download_quality": opts(QUALITY_LABELS.items()),
            "preview_quality": opts(PREVIEW_LABELS.items()),
            "caption_mode": opts(CAPTION_MODE_LABELS.items()),
            "retention_days": opts(
                (d, "Keep forever" if d == 0 else f"{d} days") for d in RETENTION_CHOICES
            ),
            "max_concurrent_downloads": opts((c, str(c)) for c in CONCURRENCY_CHOICES),
            "temp_message_minutes": opts(
                (m, "Keep" if m == 0 else f"{m} min") for m in TEMP_MESSAGE_CHOICES
            ),
            "card_cleanup_hours": opts(
                (h, "Keep" if h == 0 else f"{h} h") for h in CARD_CLEANUP_CHOICES
            ),
            "interface_mode": opts(INTERFACE_LABELS.items()),
            "theme": opts((t, t.title()) for t in THEME_CHOICES),
            "theme_family": opts(THEME_FAMILY_LABELS.items()),
            "library_view": opts((v, v.title()) for v in LIBRARY_VIEWS),
            "video_save_method": opts(VIDEO_SAVE_LABELS.items()),
            "timezone": COMMON_TIMEZONES,
            "notifications": [
                {
                    "key": key,
                    "label": label,
                    "modes": [{"value": m, "label": MODE_LABELS[m]} for m in modes],
                }
                for key, (label, modes) in NOTIFICATION_EVENTS.items()
            ],
        },
    }


@routes.get("/api/settings")
async def get_settings(request: web.Request) -> web.Response:
    return json_response(settings_payload(get_ctx(request)))


@routes.patch("/api/settings")
async def patch_settings(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    try:
        data = await request.json()
    except ValueError:
        raise ApiError(400, "invalid_json", "Request body must be JSON.") from None
    if not isinstance(data, dict) or not data or len(data) > len(EDITABLE_SETTINGS):
        raise ApiError(422, "invalid_request", "Send one or more settings to change.")
    changes: dict[str, Any] = {}
    for key, value in data.items():
        if key not in EDITABLE_SETTINGS:
            raise ApiError(422, "invalid_request", f"{key!s:.40} can't be changed here")
        try:
            changes[key] = validate_setting(key, value)
        except ValueError as exc:
            raise ApiError(422, "invalid_request", f"{key}: {exc}") from None
    preset_id = changes.get("automation_preset_id")
    if preset_id is not None and await ctx.app.repos.presets.get(preset_id) is None:
        raise ApiError(422, "invalid_request", "That caption preset no longer exists.")
    before = ctx.app.settings.current
    await ctx.app.settings.update(**changes)
    if "max_concurrent_downloads" in changes:
        await ctx.app.downloads.limiter.poke()
    mode = changes.get("interface_mode")
    if mode is not None and mode != before.interface_mode and ctx.on_interface_change:
        try:
            await ctx.on_interface_change(mode)
        except Exception:
            log.exception("Could not apply interface mode %s to Telegram", mode)
    return json_response(settings_payload(ctx))


# ---- storage, chat cleanup, accounts -----------------------------------------------------


@routes.get("/api/storage")
async def storage_info(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    usage = ctx.app.storage.usage()
    items, size = await ctx.app.cleanup.retention_preview()
    s = ctx.app.settings.current
    return json_response(
        {
            "usage": {
                "originals": usage.originals,
                "previews": usage.previews,
                "thumbnails": usage.thumbnails,
                "temp": usage.temp,
                "logs": usage.logs,
                "database": usage.database,
                "media_total": usage.media_total,
                "total": usage.total,
                "free": usage.free,
            },
            "retention": {
                "days": s.retention_days,
                "auto_cleanup": s.auto_cleanup,
                "eligible_count": len(items),
                "eligible_bytes": size,
                "eligible_statuses": list(RETENTION_ELIGIBLE),
            },
            "chat": await ctx.app.chat.summary(),
        }
    )


@routes.post("/api/storage/temp-cleanup")
async def temp_cleanup(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    active = {job.id for job in await ctx.app.repos.jobs.active()}
    count, freed = ctx.app.storage.cleanup_temp(active, min_age_seconds=60)
    return json_response({"removed": count, "freed": freed})


@routes.post("/api/storage/retention-run")
async def retention_run(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    if ctx.app.settings.current.retention_days <= 0:
        raise ApiError(400, "retention_off", "Set a retention period first.")
    count, freed = await ctx.app.cleanup.run_retention()
    return json_response({"removed": count, "freed": freed})


@routes.post("/api/chat/cleanup")
async def chat_cleanup(request: web.Request) -> web.Response:
    """Delete RepostKit's own recent Telegram messages (never videos or records)."""
    ctx = get_ctx(request)
    session = get_session(request)
    if ctx.app.chat.deleter is None:
        raise ApiError(503, "telegram_unavailable", "Telegram isn't connected in this process.")
    result = await ctx.app.chat.cleanup_now(session.user_id, [])
    return json_response(
        {"deleted": result.deleted, "skipped_old": result.skipped_old, "failed": result.failed}
    )


def connection_dict(status: Any) -> dict[str, Any]:
    return {
        "state": status.state,
        "label": status.label.split(" ", 1)[1],
        "detail": status.detail,
        "account_name": status.account_name,
        "checked_at": status.checked_at,
        "warnings": status.warnings,
    }


@routes.get("/api/accounts")
async def accounts(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    app = ctx.app
    return json_response(
        {
            "telegram": {
                "bot_username": ctx.bot_username,
                "connected": ctx.presenter is not None,
            },
            "instagram": {
                "configured": app.publishing.configured,
                **connection_dict(await app.publishing.connection_status()),
            },
        }
    )


@routes.post("/api/instagram/check")
async def instagram_check(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    status = await ctx.app.publishing.check_connection()
    return json_response({"configured": ctx.app.publishing.configured, **connection_dict(status)})


# ---- diagnostics -------------------------------------------------------------------------


def check_category(status: str, detail: str) -> str:
    """Map a health check onto the Mini App's status categories (never upgrades a claim)."""
    text = detail.lower()
    if status == OK:
        return "operational"
    if status == WARN:
        return "degraded"
    if status == FAIL:
        return "failed"
    if "not yet verified" in text or "unverified" in text or "not checked" in text:
        return "not_verified"
    if "not configured" in text or "disabled" in text:
        return "not_configured"
    return "info"


@routes.get("/api/diagnostics")
async def diagnostics(request: web.Request) -> web.Response:
    ctx = get_ctx(request)
    app = ctx.app
    report = await app.diagnostics.health()
    successes = await app.repos.media.last_success_by_platform()
    platform_rows = []
    status_by_platform = await app.diagnostics.platform_status()
    for key, name in PLATFORM_NAMES.items():
        status, detail_text = status_by_platform[key]
        platform_rows.append(
            {
                "key": key,
                "name": name,
                "category": check_category(status, detail_text),
                "detail": detail_text,
                "last_success": successes.get(key),
            }
        )
    failures = await app.repos.jobs.recent_failures(5)
    from app.downloaders.ytdlp import ytdlp_version

    versions = {
        "repostkit": __version__,
        "yt_dlp": ytdlp_version() or "not installed",
        "ffmpeg": await app.media_tools.version("ffmpeg") or "not available",
        "ffprobe": await app.media_tools.version("ffprobe") or "not available",
    }
    checks = [
        {
            "name": c.name,
            "status": c.status,
            "category": check_category(c.status, c.detail),
            "detail": app.diagnostics.sanitize(c.detail),
        }
        for c in report.checks
    ]
    overall = {"ok": "operational", "warn": "degraded", "fail": "failed"}[report.overall]
    return json_response(
        {
            "overall": overall,
            "generated_at": report.generated_at,
            "uptime": app.diagnostics.uptime,
            "checks": checks,
            "platforms": platform_rows,
            "versions": versions,
            "recent_failures": [job_dict(j) for j in failures],
        }
    )


@routes.post("/api/diagnostics/report")
async def send_report(request: web.Request) -> web.Response:
    """Send the redacted diagnostic report to the owner's Telegram chat as a text file."""
    ctx = get_ctx(request)
    session = get_session(request)
    presenter = require_presenter(ctx)
    from aiogram.types import BufferedInputFile

    report = await ctx.app.diagnostics.build_report()
    name = f"repostkit-diagnostics-{utcnow():%Y%m%d-%H%M%S}.txt"
    try:
        sent = await presenter.bot.send_document(
            session.user_id,
            BufferedInputFile(report.encode("utf-8"), filename=name),
            caption="🩺 RepostKit diagnostic report (sensitive values redacted).",
        )
    except Exception:
        log.exception("Sending the diagnostic report failed")
        raise ApiError(
            502, "telegram_failed", "Couldn't send the report through Telegram."
        ) from None
    await presenter.tag(sent, "file")
    return json_response({"message": "Report sent to your Telegram chat."})
