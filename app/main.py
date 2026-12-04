"""RepostKit entrypoint.

python -m app            run the bot (long polling)
python -m app check      validate configuration and dependencies, then exit
python -m app healthcheck  exit 0 if a running instance wrote a recent heartbeat (Docker)
python -m app devserver  local Mini App development server (isolated test data, no Telegram)
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import sys
import time

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.exceptions import TelegramNetworkError, TelegramUnauthorizedError
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand

from app import APP_NAME, TAGLINE, __version__
from app.bot.handlers import build_router
from app.bot.middleware import OwnerOnlyMiddleware
from app.bot.miniapp import apply_menu_button
from app.bot.presenter import Presenter
from app.bot.tracking import MessageTracker, make_deleter
from app.config import Config, ConfigError, load_config
from app.context import AppContext
from app.database import Database, Repositories
from app.downloaders import LinkParser, default_adapters
from app.downloaders.ytdlp import ytdlp_version
from app.publishers.instagram import InstagramClient
from app.services.automation import AutomationService
from app.services.captions import CaptionService
from app.services.chat_cleanup import ChatCleanupService
from app.services.diagnostics import DiagnosticsService
from app.services.downloads import DownloadService, PipelineConfig
from app.services.media import MediaTools
from app.services.progress import ObserverFanout, ProgressTracker
from app.services.publishing import PublishingService
from app.services.queue import QueueService, ReminderService
from app.services.settings import AppSettings, SettingsService
from app.services.storage import CleanupService, Storage
from app.utils.logsetup import setup_logging
from app.utils.redact import redact
from app.web.server import STATIC_DIR, WebContext, WebServer

log = logging.getLogger("repostkit")

HEARTBEAT_INTERVAL = 60
MAINTENANCE_INTERVAL = 6 * 3600
HEARTBEAT_MAX_AGE = 180

COMMANDS = [
    BotCommand(command="menu", description="Open the dashboard"),
    BotCommand(command="review", description="Review new videos"),
    BotCommand(command="queue", description="Posting queue"),
    BotCommand(command="library", description="Media library"),
    BotCommand(command="history", description="Published videos & activity"),
    BotCommand(command="captions", description="Caption presets & hashtags"),
    BotCommand(command="settings", description="Preferences"),
    BotCommand(command="health", description="Diagnostics"),
    BotCommand(command="instagram", description="Instagram publishing status"),
    BotCommand(command="automation", description="Publishing automation"),
    BotCommand(command="pause", description="Pause automatic publishing"),
    BotCommand(command="resume", description="Resume automatic publishing"),
    BotCommand(command="cleanup", description="Tidy up this chat"),
    BotCommand(command="app", description="Open the Mini App"),
    BotCommand(command="classic", description="Classic dashboard"),
    BotCommand(command="help", description="How RepostKit works"),
    BotCommand(command="cancel", description="Cancel the current input"),
]


def config_summary(config: Config, media: MediaTools) -> dict[str, str]:
    """Non-secret configuration for diagnostics (secrets reported only as set/unset)."""
    return {
        "TELEGRAM_BOT_TOKEN": "set",
        "TELEGRAM_OWNER_ID": f"{len(config.owner_ids)} user(s)",
        "TZ": config.tz,
        "DATA_DIR": "<DATA_DIR>",
        "LOG_LEVEL": config.log_level,
        "MAX_CONCURRENT_DOWNLOADS": str(config.max_concurrent_downloads),
        "TELEGRAM_API_BASE_URL": "custom (local Bot API server)"
        if config.telegram_api_base_url
        else "default (api.telegram.org)",
        "TELEGRAM_UPLOAD_LIMIT_MB": str(config.telegram_upload_limit_mb),
        "MAX_FILE_SIZE_MB": str(config.max_file_size_mb),
        "DOWNLOAD_TIMEOUT_SECONDS": str(config.download_timeout_seconds),
        "PROCESSING_TIMEOUT_SECONDS": str(config.processing_timeout_seconds),
        "FFMPEG": f"found ({media.source('ffmpeg')})" if media.ffmpeg else "missing",
        "FFPROBE": f"found ({media.source('ffprobe')})" if media.ffprobe else "missing",
        "YTDLP_COOKIES_FILE": "set" if config.ytdlp_cookies_file else "not set",
        "INSTAGRAM_ACCESS_TOKEN": "set" if config.instagram_access_token else "not set",
        "INSTAGRAM_USER_ID": "set" if config.instagram_user_id else "not set",
        "INSTAGRAM_LOGIN_TYPE": config.instagram_login_type,
        "INSTAGRAM_API_VERSION": config.instagram_api_version,
        "INSTAGRAM_TOKEN_EXPIRES_AT": config.instagram_token_expires_at.isoformat()
        if config.instagram_token_expires_at
        else "not set",
        "INSTAGRAM_SHARE_TO_FEED": str(config.instagram_share_to_feed),
        "MINI_APP_ENABLED": str(config.mini_app_enabled),
        "MINI_APP_PUBLIC_URL": "set" if config.mini_app_public_url else "not set",
        "MINI_APP_HOST": config.mini_app_host,
        "MINI_APP_PORT": str(config.mini_app_port),
    }


def make_instagram_client(config: Config) -> InstagramClient | None:
    if not config.instagram_configured:
        return None
    return InstagramClient(
        access_token=config.instagram_access_token.get_secret_value(),  # type: ignore[union-attr]
        user_id=config.instagram_user_id,  # type: ignore[arg-type]
        login_type=config.instagram_login_type,
        api_version=config.instagram_api_version,
    )


def make_bot(config: Config) -> Bot:
    session = None
    if config.telegram_api_base_url:
        session = AiohttpSession(api=TelegramAPIServer.from_base(config.telegram_api_base_url))
    return Bot(
        token=config.telegram_bot_token.get_secret_value(),
        session=session,
        default=DefaultBotProperties(parse_mode="HTML", link_preview_is_disabled=True),
    )


async def build_context(config: Config, storage: Storage) -> AppContext:
    db = await Database.open(storage.db_path)
    repos = Repositories(db)
    settings = SettingsService(
        repos.settings,
        AppSettings(timezone=config.tz, max_concurrent_downloads=config.max_concurrent_downloads),
    )
    await settings.load()
    media_tools = MediaTools.discover(
        config.ffmpeg_path, config.ffprobe_path, config.processing_timeout_seconds
    )
    parser = LinkParser(default_adapters())
    captions = CaptionService(repos.presets, repos.hashtags, repos.media, settings)
    await captions.seed_defaults()
    secrets = config.secret_values

    def redactor(text: str) -> str:
        return redact(text, secrets, paths=[(storage.root, "<DATA_DIR>")])

    cookies = config.ytdlp_cookies_file
    downloads = DownloadService(
        repos=repos,
        parser=parser,
        media_tools=media_tools,
        storage=storage,
        settings=settings,
        captions=captions,
        config=PipelineConfig(
            upload_limit_bytes=config.upload_limit_bytes,
            max_file_size_bytes=config.max_file_size_bytes,
            download_timeout=config.download_timeout_seconds,
            # Always the resolved binary, so yt-dlp can merge streams even when FFmpeg
            # came from the project .tools folder rather than PATH.
            ffmpeg_path=media_tools.ffmpeg,
            cookies_file=cookies.resolve() if cookies else None,
        ),
        redactor=redactor,
    )
    publishing = PublishingService(
        repos=repos,
        storage=storage,
        media_tools=media_tools,
        client=make_instagram_client(config),
        share_to_feed=config.instagram_share_to_feed,
        token_expires_at=config.instagram_token_expires_at,
        partially_configured=config.instagram_partially_configured,
        redactor=redactor,
    )
    automation = AutomationService(
        repos=repos, settings=settings, publishing=publishing, captions=captions
    )
    downloads.automation = automation
    chat = ChatCleanupService(repos.messages, repos.media, repos.publications, settings)
    diagnostics = DiagnosticsService(
        repos=repos,
        storage=storage,
        media_tools=media_tools,
        settings=settings,
        secrets=secrets,
        config_summary=config_summary(config, media_tools),
        publishing=publishing,
        chat=chat,
        parser=parser,
        automation=automation,
    )
    return AppContext(
        config=config,
        repos=repos,
        storage=storage,
        settings=settings,
        media_tools=media_tools,
        parser=parser,
        captions=captions,
        queue=QueueService(repos.media, repos.events, settings, repos.schedules),
        cleanup=CleanupService(storage, repos.media, repos.events, settings, repos.publications),
        downloads=downloads,
        diagnostics=diagnostics,
        publishing=publishing,
        chat=chat,
        automation=automation,
    )


async def maintenance_loop(app: AppContext) -> None:
    last_maintenance: float | None = None
    while True:
        app.storage.touch_heartbeat()
        try:
            await app.chat.sweep()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Chat cleanup sweep failed")
        if last_maintenance is None or time.monotonic() - last_maintenance >= MAINTENANCE_INTERVAL:
            last_maintenance = time.monotonic()
            try:
                active = {job.id for job in await app.repos.jobs.active()}
                app.storage.cleanup_temp(active, min_age_seconds=3600)
                await app.cleanup.finish_interrupted_discards()
                s = app.settings.current
                if s.auto_cleanup and s.retention_days > 0:
                    count, _ = await app.cleanup.run_retention()
                    if count:
                        log.info("Retention cleanup removed %d video(s)", count)
                await app.repos.events.prune()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.exception("Maintenance failed")
                await app.presenter.notify_owners(f"⚠️ RepostKit maintenance failed: {exc!s:.200}")
        await asyncio.sleep(HEARTBEAT_INTERVAL)


async def connect_telegram(bot: Bot) -> str:
    delay = 2
    for attempt in range(1, 6):
        try:
            me = await bot.get_me()
            return me.username or str(me.id)
        except TelegramUnauthorizedError:
            raise ConfigError(
                "Telegram rejected TELEGRAM_BOT_TOKEN (unauthorised). Check the token from "
                "@BotFather in your .env file."
            ) from None
        except TelegramNetworkError as exc:
            if attempt == 5:
                raise ConfigError(f"Could not reach Telegram: {exc}") from None
            log.warning("Telegram not reachable (%s); retrying in %ss", exc, delay)
            await asyncio.sleep(delay)
            delay *= 2
    raise AssertionError("unreachable")


async def run(config: Config) -> None:
    storage = Storage(config.data_dir)
    storage.ensure_dirs()
    setup_logging(config.log_level, storage.logs, config.secret_values)
    log.info("%s %s — %s", APP_NAME, __version__, TAGLINE)

    app = await build_context(config, storage)
    bot = make_bot(config)
    presenter = Presenter(bot, app)
    app.presenter = presenter
    progress = ProgressTracker()
    app.downloads.observer = ObserverFanout(presenter, progress)
    app.publishing.observer = presenter
    app.automation.notifier = presenter
    app.chat.deleter = make_deleter(bot)
    bot.session.middleware(MessageTracker(app.chat))

    async def telegram_check() -> tuple[bool, str]:
        try:
            me = await asyncio.wait_for(bot.get_me(), timeout=15)
        except Exception as exc:
            return False, f"unreachable: {type(exc).__name__}"
        return True, f"connected as @{me.username}"

    app.diagnostics.telegram_check = telegram_check

    tasks: list[asyncio.Task] = []
    web_server: WebServer | None = None
    web_state: dict[str, str] = {}
    app.diagnostics.mini_app_check = make_mini_app_check(config, web_state)
    try:
        username = await connect_telegram(bot)
        log.info("Connected to Telegram as @%s", username)
        if config.mini_app_enabled:
            web_server = await start_web_server(config, app, bot, progress, username, web_state)
        with contextlib.suppress(Exception):
            await apply_menu_button(bot, app)
        if not app.media_tools.ffmpeg or not app.media_tools.ffprobe:
            log.warning(
                "FFmpeg/FFprobe not found — previews and full media validation are disabled. "
                "Install FFmpeg or set FFMPEG_PATH (see README)."
            )
        for name in ("ffmpeg", "ffprobe"):
            binary = getattr(app.media_tools, name)
            if binary:
                log.info("%s: %s (%s)", name, binary, app.media_tools.source(name))
        log.info("yt-dlp %s", ytdlp_version())
        with contextlib.suppress(Exception):
            await bot.set_my_commands(COMMANDS)

        dp = Dispatcher(storage=MemoryStorage(), app=app)
        dp.update.outer_middleware(OwnerOnlyMiddleware(config.owner_ids))
        dp.include_router(build_router())

        reminders = ReminderService(
            app.repos.media, app.repos.events, app.settings, presenter.send_reminder
        )
        await app.downloads.resume_interrupted()
        try:
            await app.publishing.resume_interrupted()
        except Exception:
            log.exception("Could not settle interrupted publications")
        try:
            await app.automation.recover()
        except Exception:
            log.exception("Could not recover automatic publication claims")
        if app.publishing.configured:
            s = app.settings.current
            log.info(
                "Instagram publishing configured (%s login); publishing mode: %s%s",
                config.instagram_login_type,
                s.automation_mode,
                " (automatic publishing paused)" if s.automation_paused else "",
            )
        tasks.append(asyncio.create_task(reminders.run_forever(), name="reminders"))
        tasks.append(asyncio.create_task(app.automation.run_forever(), name="automation"))
        tasks.append(asyncio.create_task(maintenance_loop(app), name="maintenance"))
        log.info("RepostKit is running. Open your bot in Telegram and send /start.")
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if web_server is not None:
            with contextlib.suppress(Exception):
                await web_server.stop()
        await app.downloads.shutdown()
        await app.publishing.shutdown()
        await app.repos.db.close()
        await bot.session.close()
        log.info("RepostKit stopped.")


async def start_web_server(
    config: Config,
    app: AppContext,
    bot: Bot,
    progress: ProgressTracker,
    username: str,
    state: dict[str, str],
) -> WebServer | None:
    """Start the Mini App HTTP service in this process. Never fatal for the classic bot."""

    async def on_interface_change(_mode: str) -> None:
        await apply_menu_button(bot, app)

    ctx = WebContext(
        app=app,
        bot_token=config.telegram_bot_token.get_secret_value(),
        owner_ids=config.owner_ids,
        progress=progress,
        origin=config.mini_app_origin,
        bot_username=username,
        on_interface_change=on_interface_change,
    )
    server = WebServer(ctx, config.mini_app_host, config.mini_app_port)
    try:
        await server.start()
    except OSError as exc:
        state["error"] = str(exc)
        log.error(
            "Mini App web server could not start on %s:%s (%s). The classic bot keeps running.",
            config.mini_app_host,
            config.mini_app_port,
            exc,
        )
        return None
    state["running"] = "1"
    log.info(
        "Mini App web server listening on http://%s:%s%s",
        config.mini_app_host,
        config.mini_app_port,
        f" (public URL {config.mini_app_public_url})"
        if config.mini_app_public_url
        else " — set MINI_APP_PUBLIC_URL to open it from Telegram",
    )
    if config.mini_app_host not in ("127.0.0.1", "localhost", "::1"):
        log.warning(
            "MINI_APP_HOST=%s accepts connections from other machines. Every request still "
            "needs Telegram authentication, but prefer 127.0.0.1 behind a tunnel.",
            config.mini_app_host,
        )
    if not (STATIC_DIR / "index.html").is_file():
        log.warning(
            "Mini App frontend is not built (app/web/static missing) — see docs/MINI_APP.md"
        )
    return server


def make_mini_app_check(config: Config, state: dict[str, str]):  # type: ignore[no-untyped-def]
    """Diagnostics row for the Mini App: disabled, local-only, reachable or failing."""

    async def check() -> tuple[str, str]:
        if not config.mini_app_enabled:
            return "info", "disabled (optional) — classic Telegram interface only"
        if state.get("error"):
            return "fail", f"web server failed to start: {state['error'][:120]}"
        if not state.get("running"):
            return "warn", "web server not running"
        local = f"serving on {config.mini_app_host}:{config.mini_app_port}"
        if not config.mini_app_public_url:
            return "warn", f"{local}, but MINI_APP_PUBLIC_URL is not set (Telegram can't open it)"
        import aiohttp

        url = config.mini_app_public_url + "api/health"
        try:
            timeout = aiohttp.ClientTimeout(total=8)
            async with (
                aiohttp.ClientSession(timeout=timeout) as session,
                session.get(url) as resp,
            ):
                if resp.status == 200:
                    return "ok", f"{local} · public HTTPS URL reachable"
                return "warn", f"{local} · public URL answered HTTP {resp.status}"
        except Exception as exc:
            return "warn", f"{local} · public URL not reachable ({type(exc).__name__})"

    return check


async def check(config: Config) -> int:
    """Print a setup check report. Returns a process exit code."""
    ok = True
    storage = Storage(config.data_dir)
    print(f"{APP_NAME} {__version__} — configuration check\n")
    print(f"  ✔ Configuration loaded ({len(config.owner_ids)} authorised user(s), TZ={config.tz})")
    try:
        storage.ensure_dirs()
        writable, why = storage.check_writable()
        print(f"  {'✔' if writable else '✘'} Data directory: {storage.root} ({why})")
        ok &= writable
        db = await Database.open(storage.db_path)
        print(f"  ✔ Database: {storage.db_path.name} ({await db.quick_check()})")
        await db.close()
    except Exception as exc:
        print(f"  ✘ Storage/database error: {exc}")
        ok = False
    media = MediaTools.discover(config.ffmpeg_path, config.ffprobe_path)
    for name in ("ffmpeg", "ffprobe"):
        version = await media.version(name)
        binary = getattr(media, name)
        if version:
            print(f"  ✔ {name}: {version} — {binary} ({media.source(name)})")
        elif binary:
            print(f"  ! {name}: found at {binary} but failed to run")
        else:
            print(f"  ! {name}: NOT FOUND (install FFmpeg or set {name.upper()}_PATH)")
    print(f"  ✔ yt-dlp: {ytdlp_version()}")
    if config.instagram_configured:
        print(
            f"  ✔ Instagram publishing: configured ({config.instagram_login_type} login) — "
            "open 📲 Instagram in Telegram to verify the connection"
        )
    elif config.instagram_partially_configured:
        print("  ! Instagram publishing: set BOTH INSTAGRAM_ACCESS_TOKEN and INSTAGRAM_USER_ID")
    else:
        print("  · Instagram publishing: not configured (optional)")
    if not config.mini_app_enabled:
        print("  · Mini App: disabled (optional — classic Telegram interface only)")
    else:
        where = f"{config.mini_app_host}:{config.mini_app_port}"
        built = (STATIC_DIR / "index.html").is_file()
        print(
            f"  {'✔' if built else '!'} Mini App: enabled on {where}"
            + ("" if built else " — frontend not built (see docs/MINI_APP.md)")
        )
        if config.mini_app_public_url:
            print(f"  ✔ Mini App public URL: {config.mini_app_public_url}")
        else:
            print("  ! Mini App: set MINI_APP_PUBLIC_URL (an https:// URL) so Telegram can open it")
    bot = make_bot(config)
    try:
        username = await connect_telegram(bot)
        print(f"  ✔ Telegram: connected as @{username}")
    except ConfigError as exc:
        print(f"  ✘ Telegram: {exc}")
        ok = False
    finally:
        await bot.session.close()
    print("\nAll required checks passed." if ok else "\nSome checks failed — see above.")
    return 0 if ok else 1


def healthcheck(config: Config) -> int:
    storage = Storage(config.data_dir)
    try:
        age = time.time() - int(storage.heartbeat.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return 1
    return 0 if age < HEARTBEAT_MAX_AGE else 1


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(Exception):
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    args = sys.argv[1:] if argv is None else argv
    command = args[0] if args else "run"
    if command in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    if command == "devserver":
        from app.web.devserver import main as devserver_main

        return devserver_main(args[1:])
    if command not in ("run", "check", "healthcheck"):
        print(f"Unknown command {command!r}.\n{__doc__}")
        return 2
    try:
        config = load_config()
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 2
    if command == "healthcheck":
        return healthcheck(config)
    try:
        if command == "check":
            return asyncio.run(check(config))
        asyncio.run(run(config))
    except ConfigError as exc:
        print(f"\n{exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        pass
    return 0
