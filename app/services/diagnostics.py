"""Health checks and the sanitised, shareable diagnostic report.

Wording is deliberately precise: "installed" (binary found), "runs" (executed
successfully) and "verified" (a real extraction succeeded) are different claims.
"""

from __future__ import annotations

import platform as py_platform
import sys
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import timedelta
from importlib import metadata
from pathlib import Path

from app import APP_NAME, __version__
from app.database import JobStatus, Repositories
from app.database.models import ACTIVE_JOB_STATUSES
from app.downloaders import PLATFORM_NAMES
from app.downloaders.ytdlp import ytdlp_version
from app.services.media import MediaTools
from app.services.settings import SettingsService
from app.services.storage import Storage
from app.utils.logsetup import tail_log
from app.utils.redact import redact
from app.utils.text import fmt_size
from app.utils.timeutil import fmt_ago, from_iso, to_iso, utcnow

OK, WARN, FAIL, INFO = "ok", "warn", "fail", "info"
ICONS = {OK: "🟢", WARN: "🟡", FAIL: "🔴", INFO: "⚪"}
YTDLP_STALE_DAYS = 60

TelegramCheck = Callable[[], Awaitable[tuple[bool, str]]]


@dataclass
class Check:
    name: str
    status: str
    detail: str


@dataclass
class HealthReport:
    checks: list[Check] = field(default_factory=list)
    generated_at: str = ""

    def add(self, name: str, status: str, detail: str) -> None:
        self.checks.append(Check(name, status, detail))

    @property
    def overall(self) -> str:
        statuses = {c.status for c in self.checks}
        if FAIL in statuses:
            return FAIL
        if WARN in statuses:
            return WARN
        return OK


def _pkg_version(name: str) -> str:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return "not installed"


def ytdlp_age_days(version: str | None) -> int | None:
    if not version:
        return None
    try:
        y, m, d = (int(x) for x in version.split(".")[:3])
        from datetime import date

        return (date.today() - date(y, m, d)).days
    except (ValueError, TypeError):
        return None


class DiagnosticsService:
    def __init__(
        self,
        *,
        repos: Repositories,
        storage: Storage,
        media_tools: MediaTools,
        settings: SettingsService,
        secrets: list[str],
        config_summary: dict[str, str],
        telegram_check: TelegramCheck | None = None,
        started_at: float | None = None,
    ) -> None:
        self.repos = repos
        self.storage = storage
        self.media_tools = media_tools
        self.settings = settings
        self.secrets = secrets
        self.config_summary = config_summary
        self.telegram_check = telegram_check
        self.started_at = started_at or time.time()

    def sanitize(self, text: str) -> str:
        home = str(Path.home())
        return redact(
            text,
            self.secrets,
            paths=[(self.storage.root, "<DATA_DIR>"), (home, "~")],
        )

    @property
    def uptime(self) -> str:
        seconds = int(time.time() - self.started_at)
        days, rem = divmod(seconds, 86400)
        hours, rem = divmod(rem, 3600)
        minutes = rem // 60
        if days:
            return f"{days}d {hours}h {minutes}m"
        if hours:
            return f"{hours}h {minutes}m"
        return f"{minutes}m"

    async def platform_status(self) -> dict[str, tuple[str, str]]:
        """platform → (status, explanation) based on real outcomes, not assumptions."""
        outcomes = await self.repos.jobs.last_outcome_by_platform()
        successes = await self.repos.media.last_success_by_platform()
        since = to_iso(utcnow() - timedelta(hours=24))
        result: dict[str, tuple[str, str]] = {}
        for key in PLATFORM_NAMES:
            last_ok = from_iso(successes.get(key))
            outcome = outcomes.get(key)
            failures = await self.repos.jobs.failures_since(key, since)
            if outcome is None and last_ok is None:
                result[key] = (INFO, "not yet verified — no downloads attempted")
            elif outcome is not None and outcome[0] == JobStatus.FAILED.value:
                ok_txt = f"last success {fmt_ago(last_ok)}" if last_ok else "never succeeded"
                result[key] = (
                    WARN,
                    f"last attempt failed ({failures} failure(s) in 24 h; {ok_txt})",
                )
            else:
                result[key] = (OK, f"verified — last success {fmt_ago(last_ok)}")
        return result

    async def health(self) -> HealthReport:
        report = HealthReport(generated_at=to_iso(utcnow()))
        report.add("Version", INFO, f"{APP_NAME} {__version__} · uptime {self.uptime}")

        if self.telegram_check:
            ok, detail = await self.telegram_check()
            report.add("Telegram", OK if ok else FAIL, detail)

        try:
            check = await self.repos.db.quick_check()
            report.add(
                "Database",
                OK if check == "ok" else FAIL,
                "integrity ok" if check == "ok" else f"integrity check: {check}",
            )
        except Exception as exc:
            report.add("Database", FAIL, f"unavailable: {exc}")

        writable, why = self.storage.check_writable()
        usage = self.storage.usage()
        free = f", {fmt_size(usage.free)} free" if usage.free is not None else ""
        if not writable:
            report.add("Storage", FAIL, f"not writable: {why}")
        elif usage.free is not None and usage.free < 1024**3:
            report.add(
                "Storage", WARN, f"low disk space: {fmt_size(usage.media_total)} media{free}"
            )
        else:
            report.add("Storage", OK, f"{fmt_size(usage.media_total)} media{free}")

        for name in ("ffmpeg", "ffprobe"):
            binary = getattr(self.media_tools, name)
            label = "FFmpeg" if name == "ffmpeg" else "FFprobe"
            if not binary:
                report.add(
                    label,
                    FAIL if name == "ffprobe" else WARN,
                    "not installed — "
                    + ("previews disabled" if name == "ffmpeg" else "media validation limited"),
                )
                continue
            version = await self.media_tools.version(name)
            if version:
                source = self.media_tools.source(name)
                where = f"{source}, runs" if source else "installed, runs"
                report.add(label, OK, f"{version} ({where})")
            else:
                report.add(label, FAIL, "found but failed to run")

        yv = ytdlp_version()
        age = ytdlp_age_days(yv)
        if yv is None:
            report.add("yt-dlp", FAIL, "not installed")
        elif age is not None and age > YTDLP_STALE_DAYS:
            report.add("yt-dlp", WARN, f"{yv} — {age} days old, consider updating")
        else:
            report.add("yt-dlp", OK, f"{yv}")

        for key, (status, detail) in (await self.platform_status()).items():
            report.add(f"{PLATFORM_NAMES[key]} extraction", status, detail)

        active = await self.repos.jobs.count_by_status([s.value for s in ACTIVE_JOB_STATUSES])
        failed = await self.repos.jobs.count_by_status([JobStatus.FAILED.value])
        report.add("Jobs", WARN if failed else OK, f"{active} in progress · {failed} failed")
        report.add("Instagram publishing", INFO, "not configured — planned for V1.1")
        return report

    async def build_report(self) -> str:
        """Plain-text diagnostic report, sanitised for sharing with a developer."""
        health = await self.health()
        lines: list[str] = [
            f"{APP_NAME} diagnostic report",
            f"Generated: {health.generated_at} (UTC)",
            "Sensitive values (tokens, cookies, auth headers, passwords) are redacted.",
            "",
            "== Environment ==",
            f"{APP_NAME}: {__version__}",
            f"Python: {sys.version.split()[0]} ({py_platform.python_implementation()})",
            f"OS: {py_platform.platform()}",
            f"aiogram: {_pkg_version('aiogram')}",
            f"yt-dlp: {_pkg_version('yt-dlp')}",
            f"aiosqlite: {_pkg_version('aiosqlite')}",
            f"pydantic-settings: {_pkg_version('pydantic-settings')}",
            f"FFmpeg: {await self.media_tools.version('ffmpeg') or 'not available'}",
            f"FFprobe: {await self.media_tools.version('ffprobe') or 'not available'}",
            f"Uptime: {self.uptime}",
            "",
            "== Health ==",
        ]
        lines += [f"[{c.status.upper():4}] {c.name}: {c.detail}" for c in health.checks]
        lines += ["", "== Configuration (non-secret) =="]
        lines += [f"{k}: {v}" for k, v in sorted(self.config_summary.items())]
        lines += ["", "== Settings =="]
        lines += [f"{k}: {v}" for k, v in sorted(self.settings.as_dict().items())]

        counts = await self.repos.media.counts_by_status()
        lines += ["", "== Library =="]
        lines += [f"{k}: {v}" for k, v in counts.items()]
        usage = self.storage.usage()
        lines += [
            f"originals: {fmt_size(usage.originals)} · previews: {fmt_size(usage.previews)} · "
            f"thumbnails: {fmt_size(usage.thumbnails)} · temp: {fmt_size(usage.temp)} · "
            f"database: {fmt_size(usage.database)}"
        ]

        lines += ["", "== Recent failed jobs =="]
        failed = await self.repos.jobs.list_by_status([JobStatus.FAILED.value], limit=10)
        if not failed:
            lines.append("(none)")
        for job in failed:
            lines += [
                f"-- Job #{job.id} · {job.platform} · {job.error_code} · attempts {job.attempts}",
                f"   created {job.created_at} · finished {job.finished_at}",
                f"   url: {job.url}",
                f"   message: {job.error_message}",
                "   detail:",
                *[f"     {ln}" for ln in (job.error_detail or "(none)").splitlines()[-40:]],
            ]

        lines += ["", "== Recent events =="]
        for ev in await self.repos.events.recent(30):
            lines.append(f"{ev.created_at} [{ev.level}] {ev.kind}: {ev.message}")

        lines += ["", "== Log tail (last 200 lines) =="]
        lines += tail_log(self.storage.logs, 200) or ["(log file empty or missing)"]
        return self.sanitize("\n".join(lines)) + "\n"
