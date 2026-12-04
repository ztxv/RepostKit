"""Local development server for the Mini App (browser-only, isolated test data).

    python -m app devserver [--port 8090] [--data-dir ./data-dev] [--seed] [--simulate-instagram]

Safety properties:

* never reads ``.env`` or the production token, and never contacts Telegram (no polling,
  so it can't compete with a running bot);
* uses a fixed, fake bot token: its signed launch data can't authenticate against a real
  deployment, and a real deployment's data can't be read with it;
* binds to 127.0.0.1 only and refuses the production data directory;
* the authentication path is the production one: a mock ``telegram-web-app.js`` provides
  launch data *signed* with the fake token, which the server verifies like any other.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import random
import subprocess
import time
from datetime import timedelta
from pathlib import Path

from aiohttp import web

from app.config import load_config
from app.services.progress import ProgressTracker
from app.services.storage import Storage
from app.utils.timeutil import now_iso, to_iso, utcnow
from app.web.auth import sign_init_data
from app.web.server import RateLimiter, WebContext, WebServer, create_web_app

log = logging.getLogger("repostkit.dev")

# Deliberately fake and public: only ever used by the isolated development server.
DEV_TOKEN = "1000000001:DEVELOPMENT-ONLY-fake-token-for-local-testing"  # noqa: S105
DEV_OWNER_ID = 777000001
DEV_OWNER_NAME = "Dev Owner"
TELEGRAM_SCRIPT_TAG = '<script src="https://telegram.org/js/telegram-web-app.js'
MOCK_PATH = Path(__file__).resolve().parent / "dev_telegram_mock.js"


def dev_init_data(user_id: int = DEV_OWNER_ID, auth_date: int | None = None) -> str:
    user = {
        "id": user_id,
        "first_name": DEV_OWNER_NAME,
        "username": "dev_owner",
        "language_code": "en",
        "allows_write_to_pm": True,
    }
    fields = {
        "auth_date": str(int(time.time()) if auth_date is None else auth_date),
        "query_id": "AAH-dev-query",
        "user": json.dumps(user, separators=(",", ":")),
    }
    return sign_init_data(fields, DEV_TOKEN)


def transform_index(html: str) -> str:
    """Load the mock Telegram bridge instead of telegram.org (development only)."""
    start = html.find(TELEGRAM_SCRIPT_TAG)
    if start == -1:
        return html
    end = html.find("</script>", start) + len("</script>")
    return html[:start] + '<script src="dev/telegram-mock.js"></script>' + html[end:]


async def mock_script(request: web.Request) -> web.Response:
    script = MOCK_PATH.read_text(encoding="utf-8")
    script = script.replace("__INIT_DATA__", json.dumps(dev_init_data()))
    return web.Response(
        text=script, content_type="application/javascript", headers={"Cache-Control": "no-store"}
    )


class DevPresenter:
    """Stands in for the Telegram presenter so "Save Video" can be tried locally.

    It never contacts Telegram: deliveries are simulated (with a short upload delay) and
    recorded in memory. ``POST /dev/delivery-mode`` switches it to failing, for tests.
    """

    def __init__(self, delay: float = 1.2) -> None:
        self.delay = delay
        self.fail = False
        self.delivered: list[int] = []

    async def deliver_video(self, chat_id: int, item, *, explain_failures: bool = True):  # type: ignore[no-untyped-def]
        from app.bot.presenter import DELIVERY_ORIGINAL, VideoDelivery

        await asyncio.sleep(self.delay)
        if self.fail:
            raise RuntimeError("simulated Telegram failure (dev server)")
        self.delivered.append(item.id)
        return VideoDelivery(DELIVERY_ORIGINAL, "Original sent", as_video=True)

    async def send_caption(self, chat_id: int, item) -> bool:  # type: ignore[no-untyped-def]
        return bool(item.caption.strip())


def make_dev_app(ctx: WebContext) -> web.Application:
    application = create_web_app(ctx)
    application.router.add_get("/dev/telegram-mock.js", mock_script)

    async def delivery_mode(request: web.Request) -> web.Response:
        presenter = getattr(ctx.app, "presenter", None)
        if isinstance(presenter, DevPresenter):
            presenter.fail = request.query.get("mode") == "fail"
            delay = request.query.get("delay")
            if delay is not None:
                presenter.delay = max(0.0, min(float(delay), 10.0))
        return web.json_response({"ok": True})

    application.router.add_post("/dev/delivery-mode", delivery_mode)
    return application


class DevWebServer(WebServer):
    async def start(self) -> None:
        self._runner = web.AppRunner(make_dev_app(self.ctx), access_log=None, handle_signals=False)
        await self._runner.setup()
        await web.TCPSite(self._runner, "127.0.0.1", self.port).start()


# ---- demo data ---------------------------------------------------------------------------

DEMO = [
    # platform, creator, caption, status, size, pattern
    (
        "tiktok",
        "studio.nova",
        "When the beat drops at exactly the right moment 🎧",
        "PENDING_REVIEW",
        "720x1280",
        "testsrc2",
    ),
    (
        "instagram",
        "dailyloops",
        "Morning routine but make it cinematic",
        "PENDING_REVIEW",
        "720x1280",
        "smptehdbars",
    ),
    (
        "x",
        "pixelfox",
        "This took 40 hours to animate. Worth it.",
        "PENDING_REVIEW",
        "1280x720",
        "mandelbrot",
    ),
    (
        "tiktok",
        "chef.marco",
        "3-ingredient pasta you can make in 10 minutes",
        "APPROVED",
        "720x1280",
        "testsrc",
    ),
    (
        "instagram",
        "wander.lens",
        "Sunsets in Lisbon hit different",
        "QUEUED",
        "720x1280",
        "rgbtestsrc",
    ),
    (
        "tiktok",
        "gymrat.lee",
        "Form check: the right way to deadlift",
        "QUEUED",
        "720x1280",
        "pal100bars",
    ),
    (
        "x",
        "techbytes",
        "The new keyboard switch everyone is talking about",
        "QUEUED",
        "720x900",
        "yuvtestsrc",
    ),
    (
        "instagram",
        "urban.sketch",
        "Speed drawing a city skyline",
        "MARKED_PUBLISHED",
        "720x1280",
        "testsrc2",
    ),
    (
        "tiktok",
        "petpals",
        "He really thought nobody saw that",
        "MARKED_PUBLISHED",
        "720x1280",
        "cellauto",
    ),
    ("tiktok", "spam.account", "Not our style", "REJECTED", "720x1280", "smptebars"),
    (
        "reddit",
        "clipmaker42",
        "My cat discovered the robot vacuum",
        "PENDING_REVIEW",
        "1280x720",
        "testsrc2",
    ),
]


def _make_clip(ffmpeg: str, dst: Path, size: str, pattern: str, seconds: int, hue: int) -> None:
    args = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", f"{pattern}=size={size}:rate=30",
        "-f", "lavfi", "-i", f"sine=frequency={220 + hue}",
        "-t", str(seconds),
        "-vf", f"hue=h={hue},format=yuv420p",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "30",
        "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart",
        str(dst),
    ]  # fmt: skip
    subprocess.run(args, check=True, timeout=180)


async def seed(app, storage: Storage, progress: ProgressTracker) -> None:  # type: ignore[no-untyped-def]
    repos = app.repos
    if await repos.media.count() > 0:
        log.info("Dev data already present — not seeding again")
        return
    ffmpeg = app.media_tools.ffmpeg
    if not ffmpeg:
        raise SystemExit("--seed needs FFmpeg to generate demo videos")
    rng = random.Random(7)
    now = utcnow()
    for index, (platform, creator, caption, status, size, pattern) in enumerate(DEMO):
        name = storage.new_media_name(".mp4")
        path = storage.originals / name
        seconds = rng.choice([6, 9, 12, 15])
        await asyncio.to_thread(_make_clip, ffmpeg, path, size, pattern, seconds, index * 33)
        info = await app.media_tools.validate(path)
        thumb = storage.thumbnails / (path.stem + ".jpg")
        made = await app.media_tools.make_thumbnail(path, thumb, info)
        source_id = str(7_400_000_000_000_000_000 + index)
        url = {
            "tiktok": f"https://www.tiktok.com/@{creator}/video/{source_id}",
            "instagram": f"https://www.instagram.com/reel/DEMO{index:04d}/",
            "x": f"https://x.com/{creator}/status/{source_id}",
            "reddit": f"https://www.reddit.com/comments/demo{index:02d}/",
        }[platform]
        if platform == "reddit":
            source_id = f"demo{index:02d}"
        item = await repos.media.create(
            platform=platform,
            source_id=source_id,
            original_url=url,
            canonical_url=url,
            creator=creator,
            community="r/aww" if platform == "reddit" else None,
            original_caption=caption,
            caption=f"{caption}\n\nCredit: @{creator}\n\n#memes #funny #reels",
            duration=info.duration,
            width=info.width,
            height=info.height,
            file_size=path.stat().st_size,
            video_codec=info.video_codec,
            audio_codec=info.audio_codec,
            container=info.container,
            sha256=f"demo{index:060d}",
            original_path=storage.rel(path),
            thumbnail_path=storage.rel(thumb) if made else None,
        )
        created = to_iso(now - timedelta(hours=index * 7 + 1))
        await repos.db.execute(
            "UPDATE media_items SET created_at = ?, updated_at = ? WHERE id = ?",
            (created, created, item.id),
        )
        if status in ("APPROVED", "QUEUED", "MARKED_PUBLISHED"):
            await app.queue.approve(item.id)
        if status == "QUEUED":
            await app.queue.add(item.id)
        if status == "MARKED_PUBLISHED":
            await app.queue.mark_published(item.id)
        if status == "REJECTED":
            await app.queue.reject(item.id)
        await repos.events.log(
            "collected", f"Collected {platform} video #{item.id} by @{creator}", media_id=item.id
        )
    queued = await repos.media.queue()
    if queued:
        await app.queue.schedule(queued[0].id, now + timedelta(hours=3))
        await app.queue.schedule(queued[1].id, now + timedelta(days=1, hours=2))
    failed = await repos.jobs.create(
        "https://www.instagram.com/reel/PRIVATE123/",
        platform="instagram",
        canonical_url="https://www.instagram.com/reel/PRIVATE123/",
        source_id="PRIVATE123",
        chat_id=None,
    )
    await repos.jobs.update(
        failed.id,
        status="FAILED",
        attempts=1,
        error_code="LOGIN_REQUIRED",
        error_message="The platform requires a login to view this video.",
        error_detail="ERROR: [Instagram] PRIVATE123: Requested content is not available, "
        "rate-limit reached or login required.",
    )
    await repos.events.log("job_failed", f"Job #{failed.id} failed (Instagram): LOGIN_REQUIRED",
                           level="error", job_id=failed.id)  # fmt: skip
    active = await repos.jobs.create(
        "https://www.tiktok.com/@studio.nova/video/7499999999999999999",
        platform="tiktok",
        canonical_url="https://www.tiktok.com/@studio.nova/video/7499999999999999999",
        source_id="7499999999999999999",
        chat_id=None,
    )
    job = await repos.jobs.update(active.id, status="DOWNLOADING", attempts=1)
    # Demo only: a frozen in-progress job so the progress UI can be inspected.
    await progress.job_updated(job, 0.42)
    log.info("Seeded %d demo videos (%s)", len(DEMO), now_iso())


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m app devserver")
    parser.add_argument("--port", type=int, default=8090)
    parser.add_argument("--data-dir", default="./data-dev")
    parser.add_argument("--seed", action="store_true", help="create demo videos (needs FFmpeg)")
    parser.add_argument("--static-dir", default=None, help="serve the frontend from here")
    parser.add_argument(
        "--simulate-instagram",
        action="store_true",
        help="offline simulated Instagram account, to exercise publishing automation",
    )
    return parser.parse_args(argv)


async def serve(argv: list[str]) -> None:
    from app.main import build_context

    args = _parse_args(argv)
    data_dir = Path(args.data_dir).expanduser().resolve()
    protected = {Path("./data").resolve()}
    with contextlib.suppress(Exception):
        protected.add(load_config().data_dir.expanduser().resolve())
    if data_dir in protected:
        raise SystemExit(
            f"Refusing to use {data_dir}: that's the production data directory. "
            "The dev server only works on isolated test data (default ./data-dev)."
        )
    config = load_config(
        _env_file=None,
        telegram_bot_token=DEV_TOKEN,
        telegram_owner_id=str(DEV_OWNER_ID),
        data_dir=data_dir,
        tz="Europe/London",
        instagram_access_token=None,
        instagram_user_id=None,
        mini_app_enabled=True,
        mini_app_public_url=None,
    )
    storage = Storage(config.data_dir)
    storage.ensure_dirs()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    app = await build_context(config, storage)
    app.presenter = DevPresenter()  # type: ignore[assignment]  # simulated, never Telegram
    progress = ProgressTracker()
    app.downloads.observer = progress
    if args.seed:
        await seed(app, storage, progress)
    automation_task = None
    if args.simulate_instagram:
        from app.web.dev_publisher import SimulatedPublisher

        app.publishing.client = SimulatedPublisher()  # offline: never contacts Meta
        await app.publishing.check_connection()
        automation_task = asyncio.create_task(app.automation.run_forever(), name="automation")
    ctx = WebContext(
        app=app,
        bot_token=DEV_TOKEN,
        owner_ids=config.owner_ids,
        progress=progress,
        bot_username="repostkit_dev_bot",
        index_transform=transform_index,
        # The E2E suite signs in once per test; production keeps its strict default.
        auth_limiter=RateLimiter(500, 60),
    )
    if args.static_dir:
        ctx.static_dir = Path(args.static_dir).resolve()
    server = DevWebServer(ctx, "127.0.0.1", args.port)
    await server.start()
    print(f"RepostKit dev server: http://127.0.0.1:{args.port}/  (data: {data_dir})", flush=True)
    try:
        await asyncio.Event().wait()
    finally:
        if automation_task:
            automation_task.cancel()
        await server.stop()
        await app.downloads.shutdown()
        await app.repos.db.close()


def main(argv: list[str]) -> int:
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(serve(argv))
    return 0
