"""The optional, authenticated HTTP service behind the Telegram Mini App.

It runs inside the same process and event loop as the bot (``python -m app``), sharing the
one ``AppContext``: the same SQLite connection, download pipeline, reminder loop and
settings. Starting it never creates a second worker.

Security layers (outermost first):

* security headers on every response (CSP, nosniff, no referrer, frame-ancestors limited
  to Telegram Web), and ``Cache-Control: no-store`` on API responses;
* sanitised JSON errors (no stack traces), request size limit;
* same-origin enforcement for state-changing requests (no CORS is ever granted);
* bearer-token sessions created only from verified Telegram ``initData`` of an owner;
* per-client rate limits;
* media served only through short-lived signed URLs, from paths confined to DATA_DIR.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from aiohttp import web
from pydantic import ValidationError

from app.context import AppContext
from app.database.models import InvalidTransition
from app.database.repositories import NotFound, OpenPublicationExists
from app.services.actions import ActionError, MediaActions
from app.services.automation import AutomationError
from app.services.captions import CaptionError
from app.services.posters import PosterService
from app.services.progress import ProgressTracker
from app.web.auth import MediaSigner, Session, SessionStore
from app.web.delivery import DeliveryManager

log = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_BODY = 64 * 1024
TELEGRAM_SCRIPT = "https://telegram.org"
CSP = "; ".join(
    [
        "default-src 'self'",
        f"script-src 'self' {TELEGRAM_SCRIPT}",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "media-src 'self' blob:",
        "connect-src 'self'",
        "font-src 'self'",
        "object-src 'none'",
        "base-uri 'none'",
        "form-action 'none'",
        # Telegram Web runs Mini Apps in an iframe; native clients use their own web view.
        "frame-ancestors 'self' https://web.telegram.org https://*.telegram.org",
    ]
)
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}
PUBLIC_API = {("POST", "/api/auth/session"), ("GET", "/api/health")}
_ASSET_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$")
ROOT_FILES = {"logo.svg", "favicon.svg", "icon-192.png", "apple-touch-icon.png", "theme-boot.js"}
# Root files that must be revalidated on every load (they change with each release).
REVALIDATE_FILES = {"theme-boot.js"}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.extra = extra


class RateLimiter:
    """Sliding-window limiter: at most ``limit`` events per ``window`` seconds per key."""

    def __init__(self, limit: int, window: float = 60.0, max_keys: int = 2048) -> None:
        self.limit = limit
        self.window = window
        self.max_keys = max_keys
        self._hits: dict[str, deque[float]] = {}

    def allow(self, key: str, now: float | None = None) -> bool:
        current = time.monotonic() if now is None else now
        hits = self._hits.get(key)
        if hits is None:
            if len(self._hits) >= self.max_keys:
                self._hits.clear()  # crude but bounded; legitimate clients just retry
            hits = self._hits[key] = deque()
        while hits and current - hits[0] > self.window:
            hits.popleft()
        if len(hits) >= self.limit:
            return False
        hits.append(current)
        return True


@dataclass
class WebContext:
    app: AppContext
    bot_token: str
    owner_ids: frozenset[int]
    sessions: SessionStore = field(default_factory=SessionStore)
    signer: MediaSigner = field(default_factory=MediaSigner)
    progress: ProgressTracker = field(default_factory=ProgressTracker)
    posters: PosterService | None = None
    actions: MediaActions | None = None
    static_dir: Path = STATIC_DIR
    # The public origin (from MINI_APP_PUBLIC_URL). When unset, the request's own host is used.
    origin: str | None = None
    bot_username: str | None = None
    # Called after the interface mode changes (configures the Telegram menu button).
    on_interface_change: Callable[[str], Awaitable[None]] | None = None
    # Development server only: rewrites index.html (never set in production).
    index_transform: Callable[[str], str] | None = None
    auth_limiter: RateLimiter = field(default_factory=lambda: RateLimiter(20, 60))
    api_limiter: RateLimiter = field(default_factory=lambda: RateLimiter(600, 60))
    file_limiter: RateLimiter = field(default_factory=lambda: RateLimiter(1200, 60))
    started_at: float = field(default_factory=time.time)
    # Mini App "Save Video" deliveries into the owner's Telegram chat (V2.2).
    deliveries: DeliveryManager = field(default_factory=DeliveryManager)

    def __post_init__(self) -> None:
        if self.posters is None:
            self.posters = PosterService(self.app.storage, self.app.media_tools)
        if self.actions is None:
            self.actions = MediaActions(
                self.app.queue, self.app.cleanup, self.app.repos.publications
            )

    @property
    def presenter(self) -> Any | None:
        """The Telegram presenter, when the bot is running in this process."""
        return getattr(self.app, "presenter", None)


WEB_CTX: web.AppKey[WebContext] = web.AppKey("repostkit_web", WebContext)
SESSION_KEY: web.RequestKey[Session] = web.RequestKey("repostkit_session", Session)


def get_ctx(request: web.Request) -> WebContext:
    return request.app[WEB_CTX]


def get_session(request: web.Request) -> Session:
    session = request.get(SESSION_KEY)
    if session is None:  # pragma: no cover - the auth middleware guarantees it
        raise ApiError(401, "unauthorized", "Sign in again.")
    return session


def json_response(data: Any, status: int = 200) -> web.Response:
    return web.json_response(
        data, status=status, dumps=lambda obj: json.dumps(obj, ensure_ascii=False)
    )


def error_response(status: int, code: str, message: str, **extra: Any) -> web.Response:
    return json_response({"error": {"code": code, "message": message, **extra}}, status)


def _client_key(request: web.Request) -> str:
    return request.remote or "unknown"


def _expected_origin(request: web.Request) -> str:
    ctx = get_ctx(request)
    if ctx.origin:
        return ctx.origin
    return f"{request.scheme}://{request.host}"


@web.middleware
async def error_middleware(
    request: web.Request, handler: Callable[[web.Request], Awaitable[web.StreamResponse]]
) -> web.StreamResponse:
    try:
        return await handler(request)
    except ApiError as exc:
        return error_response(exc.status, exc.code, exc.message, **exc.extra)
    except ValidationError as exc:
        first = exc.errors()[0] if exc.errors() else {}
        where = ".".join(str(p) for p in first.get("loc", ()) if p != "body")
        message = str(first.get("msg", "invalid request")).removeprefix("Value error, ")
        return error_response(422, "invalid_request", f"{where}: {message}" if where else message)
    except InvalidTransition:
        return error_response(
            409,
            "invalid_transition",
            "That action isn't available for this video's current status.",
        )
    except ActionError as exc:
        return error_response(409, exc.code, exc.message)
    except OpenPublicationExists:
        return error_response(
            409, "publishing", "This video already has a publication in progress."
        )
    except NotFound:
        return error_response(404, "not_found", "That item no longer exists.")
    except CaptionError as exc:
        return error_response(400, "invalid_caption", str(exc))
    except AutomationError as exc:
        return error_response(exc.status, exc.code, exc.message)
    except web.HTTPRequestEntityTooLarge:
        return error_response(413, "too_large", "Request is too large.")
    except web.HTTPException as exc:
        if request.path.startswith("/api/"):
            code = "not_found" if exc.status == 404 else "http_error"
            return error_response(exc.status, code, exc.reason or "Request failed.")
        raise
    except Exception:
        log.exception("Mini App request failed: %s %s", request.method, request.path)
        return error_response(500, "internal", "Something went wrong. Details are in the logs.")


@web.middleware
async def guard_middleware(
    request: web.Request, handler: Callable[[web.Request], Awaitable[web.StreamResponse]]
) -> web.StreamResponse:
    """Origin check, authentication and rate limiting for /api/*."""
    path = request.path
    if not path.startswith("/api/"):
        return await handler(request)
    ctx = get_ctx(request)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origin = request.headers.get("Origin")
        if origin is not None and origin != _expected_origin(request):
            raise ApiError(403, "bad_origin", "Cross-origin requests are not allowed.")
        if request.content_type not in ("application/json", "application/octet-stream", ""):
            raise ApiError(415, "unsupported_media_type", "Send JSON.")
    if request.method == "OPTIONS":
        raise ApiError(405, "method_not_allowed", "Not allowed.")
    if path.startswith("/api/files/"):
        if not ctx.file_limiter.allow(_client_key(request)):
            raise ApiError(429, "rate_limited", "Too many requests. Slow down a little.")
        return await handler(request)
    if (request.method, path) in PUBLIC_API:
        if path == "/api/auth/session" and not ctx.auth_limiter.allow(_client_key(request)):
            raise ApiError(429, "rate_limited", "Too many sign-in attempts. Wait a minute.")
        return await handler(request)
    header = request.headers.get("Authorization", "")
    token = header[7:].strip() if header.startswith("Bearer ") else None
    session = ctx.sessions.get(token)
    if session is None or session.user_id not in ctx.owner_ids:
        raise ApiError(401, "unauthorized", "Your session has expired.")
    if not ctx.api_limiter.allow(f"s:{session.token[:16]}"):
        raise ApiError(429, "rate_limited", "Too many requests. Slow down a little.")
    request[SESSION_KEY] = session
    return await handler(request)


async def _on_prepare(request: web.Request, response: web.StreamResponse) -> None:
    for key, value in SECURITY_HEADERS.items():
        response.headers.setdefault(key, value)
    response.headers["Server"] = "RepostKit"
    if request.path.startswith("/api/") and not request.path.startswith("/api/files/"):
        response.headers["Cache-Control"] = "no-store"


# ---- static frontend ---------------------------------------------------------------------

_FALLBACK_INDEX = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>RepostKit</title><style>body{font:16px system-ui;background:#101016;color:#f5f5f7;
display:grid;place-items:center;min-height:100vh;margin:0;padding:24px;text-align:center}
code{background:#1e1e29;padding:2px 6px;border-radius:6px}</style></head><body><div>
<h1>RepostKit</h1><p>The Mini App frontend has not been built.</p>
<p>Run <code>npm ci &amp;&amp; npm run build</code> in <code>frontend/</code>, then restart.</p>
<p>The classic Telegram bot keeps working meanwhile.</p></div></body></html>"""


async def index(request: web.Request) -> web.StreamResponse:
    ctx = get_ctx(request)
    path = ctx.static_dir / "index.html"
    try:
        html = path.read_text(encoding="utf-8")
    except OSError:
        html = _FALLBACK_INDEX
    if ctx.index_transform is not None:
        html = ctx.index_transform(html)
    return web.Response(
        text=html,
        content_type="text/html",
        headers={"Cache-Control": "no-cache"},
    )


async def static_asset(request: web.Request) -> web.StreamResponse:
    ctx = get_ctx(request)
    name = request.match_info["name"]
    if not _ASSET_RE.fullmatch(name) or ".." in name:
        raise web.HTTPNotFound()
    path = (ctx.static_dir / "assets" / name).resolve()
    if not path.is_relative_to(ctx.static_dir.resolve()) or not path.is_file():
        raise web.HTTPNotFound()
    return web.FileResponse(path, headers={"Cache-Control": "public, max-age=31536000, immutable"})


async def root_file(request: web.Request) -> web.StreamResponse:
    ctx = get_ctx(request)
    name = request.match_info["name"]
    if name not in ROOT_FILES:
        raise web.HTTPNotFound()
    path = ctx.static_dir / name
    if not path.is_file():
        raise web.HTTPNotFound()
    cache = "no-cache" if name in REVALIDATE_FILES else "public, max-age=86400"
    return web.FileResponse(path, headers={"Cache-Control": cache})


def create_web_app(ctx: WebContext) -> web.Application:
    from app.web import api

    application = web.Application(
        middlewares=[error_middleware, guard_middleware], client_max_size=MAX_BODY
    )
    application[WEB_CTX] = ctx
    application.on_response_prepare.append(_on_prepare)
    application.add_routes(api.routes)
    application.router.add_get("/", index)
    application.router.add_get("/assets/{name}", static_asset)
    application.router.add_get("/{name}", root_file)
    return application


class WebServer:
    """Runs the web application on the current event loop (no extra process or thread)."""

    def __init__(self, ctx: WebContext, host: str, port: int) -> None:
        self.ctx = ctx
        self.host = host
        self.port = port
        self._runner: web.AppRunner | None = None

    async def start(self) -> None:
        self._runner = web.AppRunner(
            create_web_app(self.ctx), access_log=None, handle_signals=False
        )
        await self._runner.setup()
        site = web.TCPSite(self._runner, self.host, self.port)
        await site.start()

    async def stop(self) -> None:
        await self.ctx.deliveries.shutdown()
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None
