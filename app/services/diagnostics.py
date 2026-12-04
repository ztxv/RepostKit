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
from typing import Any

from app import APP_NAME, __version__
from app.database import JobStatus, Repositories
from app.database.models import ACTIVE_JOB_STATUSES
from app.downloaders import PLATFORM_NAMES, LinkParser
from app.downloaders.ytdlp import ytdlp_version
from app.services.chat_cleanup import ChatCleanupService
from app.services.media import MediaTools
from app.services.publishing import (
    AUTH_EXPIRED,
    CONNECTED,
    NOT_CONFIGURED,
    UNAVAILABLE,
    UNVERIFIED,
    VERIFIED,
    PublishingService,
)
from app.services.settings import (
    NOTIFICATION_EVENTS,
    SettingsService,
    hours_label,
    minutes_label,
    retention_label,
)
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
        publishing: PublishingService | None = None,
        chat: ChatCleanupService | None = None,
        parser: LinkParser | None = None,
        automation: Any = None,
    ) -> None:
        self.parser = parser
        self.automation = automation  # V2.4 AutomationService (optional)
        self.publishing = publishing
        self.chat = chat
        self.repos = repos
        self.storage = storage
        self.media_tools = media_tools
        self.settings = settings
        self.secrets = secrets
        self.config_summary = config_summary
        self.telegram_check = telegram_check
        self.started_at = started_at or time.time()
        # Optional async check for the Mini App web service (set by main.run).
        self.mini_app_check: Callable[[], Awaitable[tuple[str, str]]] | None = None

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
            reason = self._unavailable(key)
            if reason:
                # Recognised, but no legitimate way to collect it yet: never "verified".
                result[key] = (INFO, f"links recognised; collection not available — {reason}")
                continue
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

    def _unavailable(self, platform: str) -> str | None:
        if self.parser is None:
            return None
        try:
            return self.parser.adapter_for(platform).unavailable_reason()
        except KeyError:
            return None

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
        await self._publishing_checks(report)
        if self.mini_app_check is not None:
            try:
                status, detail = await self.mini_app_check()
            except Exception as exc:
                status, detail = WARN, f"check failed: {type(exc).__name__}"
            report.add("Mini App", status, detail)
        s = self.settings.current
        silent = [
            label
            for key, (label, _modes) in NOTIFICATION_EVENTS.items()
            if s.notify_mode(key) != "notify"
        ]
        report.add(
            "Notifications",
            INFO,
            "all events notify" if not silent else "quiet/off: " + ", ".join(silent),
        )
        chat_parts = [
            f"temporary notices {minutes_label(s.temp_message_minutes).lower()}",
            f"video cards {hours_label(s.card_cleanup_hours).lower()}",
            f"link messages {'removed' if s.delete_link_messages else 'kept'}",
        ]
        report.add("Chat cleanup", INFO, " · ".join(chat_parts))
        retention = (
            f"retention {retention_label(s.retention_days)}, automatic cleanup "
            f"{'on' if s.auto_cleanup else 'off'}"
        )
        report.add("Media retention", INFO, retention)
        return report

    async def _publishing_checks(self, report: HealthReport) -> None:
        pub = self.publishing
        if pub is None:
            report.add("Instagram publishing", INFO, "not configured (optional)")
            return
        status = await pub.connection_status()
        level = {
            NOT_CONFIGURED: INFO,
            UNVERIFIED: INFO,
            CONNECTED: OK,
            VERIFIED: OK,
            AUTH_EXPIRED: FAIL,
            UNAVAILABLE: WARN,
        }[status.state]
        if status.state == NOT_CONFIGURED and pub.partially_configured:
            level = WARN
        detail = status.label.split(" ", 1)[1]
        if status.state != NOT_CONFIGURED:
            detail += f" — {status.detail}"
        report.add("Instagram publishing", level, detail)
        for warning in status.warnings:
            report.add("Instagram token", WARN, warning)
        if status.state == NOT_CONFIGURED:
            return
        repo = self.repos.publications
        open_count = await repo.count_by_status(
            ["PREPARING", "UPLOADING", "PROCESSING", "PUBLISHING"]
        )
        uncertain = await repo.count_by_status(["UNCERTAIN"])
        failed = await repo.count_by_status(["FAILED"])
        last = await repo.last_published()
        last_txt = f"last published {fmt_ago(from_iso(last.published_at))}" if last else "none yet"
        report.add(
            "Publishing jobs",
            WARN if uncertain else OK,
            f"{open_count} in progress · {uncertain} uncertain · {failed} failed · {last_txt}",
        )
        await self._automation_checks(report)

    async def _automation_checks(self, report: HealthReport) -> None:
        """V2.4: publishing mode, pause state, schedules and scheduler health."""
        if self.automation is None:
            return
        st = await self.automation.status()
        level = INFO
        if st["state"] == "instagram_unavailable":
            level = FAIL
        elif st["attention"] or st["overdue"]:
            level = WARN
        detail = f"{st['mode_label']}" + (" · ⏸️ paused" if st["paused"] else "")
        detail += (
            f" · {st['scheduled']} scheduled · {st['publishing']} publishing · "
            f"{st['attention']} need attention · {st['overdue']} overdue"
        )
        if st["next"]:
            detail += f" · next {st['next']['at']} (video #{st['next']['media_id']})"
        report.add("Publishing automation", level, detail)
        sched = st["scheduler"]
        if sched["error"]:
            report.add("Automation scheduler", WARN, f"last loop error: {sched['error']}")
        elif sched["last_tick_at"]:
            report.add(
                "Automation scheduler",
                OK,
                f"running · last check {fmt_ago(from_iso(sched['last_tick_at']))} · "
                f"every {int(sched['interval_seconds'])} s · missed after "
                f"{sched['grace_minutes']} min",
            )
        elif st["scheduled"]:
            report.add("Automation scheduler", WARN, "not running in this process")
        last = st["last_auto"]
        if last:
            report.add(
                "Last automatic publication",
                OK if last["status"] == "PUBLISHED" else WARN,
                f"{last['status'].lower()} · video #{last['media_id']} · "
                f"{fmt_ago(from_iso(last['at']))}",
            )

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

        lines += ["", "== Instagram publications (recent) =="]
        pubs = await self.repos.publications.list_by_status(
            [
                "FAILED",
                "UNCERTAIN",
                "PUBLISHED",
                "PREPARING",
                "UPLOADING",
                "PROCESSING",
                "PUBLISHING",
            ],
            limit=15,
        )
        if not pubs:
            lines.append("(none)")
        for p in pubs:
            lines += [
                f"-- Publication #{p.id} · video #{p.media_id} · {p.status} · {p.origin} · "
                f"error {p.error_code or '-'}" + (f"/{p.error_subcode}" if p.error_subcode else ""),
                f"   created {p.created_at} · finished {p.finished_at} · "
                f"container {'set' if p.container_id else 'none'} ({p.container_status or '-'})"
                f" · variant {p.source_variant or '-'}",
                f"   message: {p.error_message or '-'}",
                f"   detail: {p.error_detail or '-'}",
            ]

        lines += ["", "== Automatic publication schedules (open) =="]
        open_scheds = await self.repos.schedules.list_open(limit=30)
        if not open_scheds:
            lines.append("(none)")
        for sc in open_scheds:
            lines.append(
                f"-- Schedule #{sc.id} · video #{sc.media_id} · {sc.origin} · {sc.status} · "
                f"at {sc.scheduled_at} · attempts {sc.attempts} · "
                f"hold {sc.hold_reason or '-'} · error {sc.last_error or '-'}"
            )

        lines += ["", "== Recent events =="]
        for ev in await self.repos.events.recent(30):
            lines.append(f"{ev.created_at} [{ev.level}] {ev.kind}: {ev.message}")

        lines += ["", "== Log tail (last 200 lines) =="]
        lines += tail_log(self.storage.logs, 200) or ["(log file empty or missing)"]
        return self.sanitize("\n".join(lines)) + "\n"
