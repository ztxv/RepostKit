"""Everyday preferences, editable from Telegram and persisted in SQLite."""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields, replace
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.database.repositories import SettingsRepository

QUALITY_CHOICES = ("original", "1080", "720")
PREVIEW_CHOICES = ("720", "480")
CAPTION_MODES = ("default", "random", "none")
RETENTION_CHOICES = (0, 7, 30, 90)  # 0 = keep indefinitely
CONCURRENCY_CHOICES = (1, 2, 3, 4)

QUALITY_LABELS = {"original": "Original", "1080": "Up to 1080p", "720": "Up to 720p"}
PREVIEW_LABELS = {"720": "720p", "480": "480p"}
CAPTION_MODE_LABELS = {"default": "Default preset", "random": "Random preset", "none": "No preset"}


# ---- V2 interface preferences ------------------------------------------------------------
# "classic" keeps the V1 Telegram dashboard as the primary interface (default, so existing
# installations behave exactly as before); "miniapp" makes the Mini App primary.
INTERFACE_MODES = ("classic", "miniapp")
INTERFACE_LABELS = {"classic": "Classic Telegram", "miniapp": "Mini App"}
THEME_CHOICES = ("system", "dark", "light")
# V2.5: visual identity ("theme family"); THEME_CHOICES above is its colour mode.
THEME_FAMILIES = ("obsidian", "glacier", "studio")
THEME_FAMILY_LABELS = {"obsidian": "Obsidian", "glacier": "Glacier", "studio": "Studio"}
LIBRARY_VIEWS = ("grid", "list")
# V2.2: what the Mini App's "Save Video" button does. "telegram" delivers the video into the
# bot chat as native Telegram media (save it from there, e.g. "Save to Photos" on iPhone);
# "file" downloads a file through the Mini App (on iPhone this lands in the Files app).
# Classic mode is unaffected: its "Get original" always sends through Telegram.
VIDEO_SAVE_METHODS = ("telegram", "file")
VIDEO_SAVE_LABELS = {"telegram": "Telegram chat", "file": "Download file"}


COMMON_TIMEZONES = [
    "UTC",
    "Europe/London",
    "Europe/Berlin",
    "America/New_York",
    "America/Chicago",
    "America/Los_Angeles",
    "Asia/Dubai",
    "Asia/Karachi",
    "Asia/Kolkata",
    "Asia/Singapore",
    "Australia/Sydney",
]


def retention_label(days: int) -> str:
    return "Indefinitely" if days == 0 else f"{days} days"


# ---- notifications ----------------------------------------------------------------------
# "notify" = normal message with sound/vibration, "silent" = delivered with Telegram's
# disable_notification flag (no sound), "off" = no message at all (only where safe).
NOTIFY = "notify"
SILENT = "silent"
OFF = "off"
NOTIFY_LABELS = {NOTIFY: "🔔 Notify", SILENT: "🔕 Silent", OFF: "✖️ Off"}

# key → (label, allowed modes). "Off" is only offered where nothing important is lost:
# a failed download stays in Failed Jobs, a duplicate is simply not collected again.
NOTIFICATION_EVENTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "notify_download_started": ("Download started", (SILENT, NOTIFY, OFF)),
    "notify_download_completed": ("Download completed", (NOTIFY, SILENT)),
    "notify_download_failed": ("Download failed", (NOTIFY, SILENT)),
    "notify_duplicate": ("Duplicate detected", (SILENT, NOTIFY, OFF)),
    "notify_reminder": ("Posting reminder", (NOTIFY, SILENT)),
    "notify_publish_success": ("Publication successful", (NOTIFY, SILENT)),
    "notify_publish_failed": ("Publication failed", (NOTIFY, SILENT)),
    # V2.4 automation
    "notify_auto_scheduled": ("Automatic publication scheduled", (SILENT, NOTIFY, OFF)),
    "notify_auto_upcoming": ("Upcoming automatic publication", (SILENT, NOTIFY)),
    "notify_auto_missed": ("Missed or held publication", (NOTIFY, SILENT)),
}

# ---- V2.4 publishing automation ------------------------------------------------------------
# "manual" (default, V2.3 behaviour) never publishes on its own. "instant" and "delayed"
# enrol links accepted *after* the owner enabled them; the decision is stored on each job.
AUTOMATION_MODES = ("manual", "instant", "delayed")
AUTOMATION_MODE_LABELS = {
    "manual": "Manual Review",
    "instant": "Instant Auto-Publish",
    "delayed": "Delayed Auto-Publish",
}
# Durations are stored in minutes. Presets are suggestions; any whole number of minutes in
# range is accepted (custom durations).
DELAY_PRESETS = (5, 15, 30, 60, 120, 360, 720, 1440, 2880, 10080)
MAX_DELAY_MINUTES = 30 * 24 * 60
INTERVAL_PRESETS = (0, 5, 15, 30, 60, 120, 360, 720, 1440)  # 0 = don't space out
MAX_INTERVAL_MINUTES = 7 * 24 * 60
AUTO_CAPTION_MODES = ("default", "preset", "random", "attribution", "none")
AUTO_CAPTION_LABELS = {
    "default": "Video's default caption",
    "preset": "Specific preset",
    "random": "Random preset",
    "attribution": "Attribution only",
    "none": "No caption",
}
MISSED_POLICIES = ("hold", "publish", "cancel")
MISSED_POLICY_LABELS = {
    "hold": "Hold for review",
    "publish": "Publish when available",
    "cancel": "Cancel schedule",
}
UPCOMING_LEAD_CHOICES = (0, 5, 15, 30, 60)  # minutes before; 0 = off


def duration_label(minutes: int) -> str:
    """5 min · 1 h · 1 h 30 min · 2 days · 1 day 6 h."""
    if minutes <= 0:
        return "Off"
    days, rest = divmod(minutes, 1440)
    hours, mins = divmod(rest, 60)
    parts = []
    if days:
        parts.append(f"{days} day" + ("s" if days != 1 else ""))
    if hours:
        parts.append(f"{hours} h")
    if mins:
        parts.append(f"{mins} min")
    return " ".join(parts)


# ---- Telegram chat cleanup --------------------------------------------------------------
# Telegram lets a bot delete messages only while they are less than 48 hours old, so every
# automatic delay stays well inside that window.
TEMP_MESSAGE_CHOICES = (0, 1, 5, 30)  # minutes; 0 = keep
CARD_CLEANUP_CHOICES = (0, 1, 6, 24)  # hours; 0 = keep


def minutes_label(minutes: int) -> str:
    return "Keep" if minutes == 0 else f"after {minutes} min"


def hours_label(hours: int) -> str:
    return "Keep" if hours == 0 else f"after {hours} h"


@dataclass(frozen=True)
class AppSettings:
    download_quality: str = "original"
    preview_quality: str = "720"
    caption_mode: str = "default"
    default_preset_id: int | None = None
    default_hashtag_group_id: int | None = None
    timezone: str = "UTC"
    duplicate_detection: bool = True
    reminders_enabled: bool = True
    error_notifications: bool = True
    retention_days: int = 0
    auto_cleanup: bool = False
    max_concurrent_downloads: int = 2
    seeded: bool = False
    # V1.1 notifications (recommended defaults: progress quiet, outcomes audible)
    notify_download_started: str = SILENT
    notify_download_completed: str = NOTIFY
    notify_download_failed: str = NOTIFY
    notify_duplicate: str = SILENT
    notify_reminder: str = NOTIFY
    notify_publish_success: str = NOTIFY
    notify_publish_failed: str = NOTIFY
    # V1.1 Telegram chat cleanup (all off by default: V1.0 behaviour is unchanged)
    temp_message_minutes: int = 0
    card_cleanup_hours: int = 0
    delete_link_messages: bool = False
    replace_dashboard: bool = False
    # V2 interface preferences (shared by the bot and the Mini App)
    interface_mode: str = "classic"
    theme: str = "system"
    theme_family: str = "obsidian"  # V2.5 appearance; purely presentational
    reduced_motion: bool = False
    library_view: str = "grid"
    # V2.2 Mini App "Save Video" behaviour
    video_save_method: str = "telegram"
    # V2.3 "Clear history": finished jobs and log entries up to this UTC instant are hidden
    # from Activity (nothing is deleted). None = show everything.
    activity_cleared_at: str | None = None
    # V2.4 publishing automation. Manual Review is the default for new and existing
    # installations; automatic modes are only ever switched on by the owner (with a
    # confirmation), never by installation, migration or startup.
    automation_mode: str = "manual"
    automation_enabled_at: str | None = None  # when the current automatic mode was confirmed
    automation_paused: bool = False
    automation_delay_minutes: int = 60
    automation_interval_minutes: int = 0
    automation_caption: str = "default"
    automation_preset_id: int | None = None
    automation_missed_policy: str = "hold"
    automation_upcoming_minutes: int = 15
    notify_auto_scheduled: str = SILENT
    notify_auto_upcoming: str = SILENT
    notify_auto_missed: str = NOTIFY

    def notify_mode(self, key: str) -> str:
        return getattr(self, key)

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


def validate_setting(key: str, value: Any) -> Any:
    """Validate and normalise a single setting; raises ValueError on bad input."""
    if key == "download_quality":
        if value not in QUALITY_CHOICES:
            raise ValueError("invalid download quality")
    elif key == "preview_quality":
        if value not in PREVIEW_CHOICES:
            raise ValueError("invalid preview quality")
    elif key == "caption_mode":
        if value not in CAPTION_MODES:
            raise ValueError("invalid caption mode")
    elif key == "automation_mode":
        if value not in AUTOMATION_MODES:
            raise ValueError("invalid publishing mode")
    elif key == "automation_delay_minutes":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("the delay must be a whole number of minutes")
        if not 1 <= value <= MAX_DELAY_MINUTES:
            raise ValueError("the delay must be between 1 minute and 30 days")
    elif key == "automation_interval_minutes":
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("the interval must be a whole number of minutes")
        if not 0 <= value <= MAX_INTERVAL_MINUTES:
            raise ValueError("the interval must be between 0 (off) and 7 days")
    elif key == "automation_caption":
        if value not in AUTO_CAPTION_MODES:
            raise ValueError("invalid caption behaviour")
    elif key == "automation_missed_policy":
        if value not in MISSED_POLICIES:
            raise ValueError("invalid missed-schedule policy")
    elif key == "automation_upcoming_minutes":
        if value not in UPCOMING_LEAD_CHOICES:
            raise ValueError("invalid advance notification")
    elif key in ("default_preset_id", "default_hashtag_group_id", "automation_preset_id"):
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, int) or value <= 0
        ):
            raise ValueError("invalid identifier")
    elif key == "timezone":
        try:
            ZoneInfo(str(value))
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown time zone {value!r}") from exc
    elif key in (
        "duplicate_detection",
        "reminders_enabled",
        "error_notifications",
        "auto_cleanup",
        "seeded",
        "delete_link_messages",
        "replace_dashboard",
        "reduced_motion",
        "automation_paused",
    ):
        if not isinstance(value, bool):
            raise ValueError(f"{key} must be on/off")
    elif key in NOTIFICATION_EVENTS:
        if value not in NOTIFICATION_EVENTS[key][1]:
            raise ValueError(f"invalid notification mode for {key}")
    elif key == "temp_message_minutes":
        if value not in TEMP_MESSAGE_CHOICES:
            raise ValueError("invalid temporary-message cleanup delay")
    elif key == "card_cleanup_hours":
        if value not in CARD_CLEANUP_CHOICES:
            raise ValueError("invalid video-card cleanup delay")
    elif key == "interface_mode":
        if value not in INTERFACE_MODES:
            raise ValueError("invalid interface mode")
    elif key == "theme":
        if value not in THEME_CHOICES:
            raise ValueError("invalid theme")
    elif key == "theme_family":
        if value not in THEME_FAMILIES:
            raise ValueError("invalid theme family")
    elif key == "library_view":
        if value not in LIBRARY_VIEWS:
            raise ValueError("invalid library view")
    elif key == "video_save_method":
        if value not in VIDEO_SAVE_METHODS:
            raise ValueError("invalid video save method")
    elif key in ("activity_cleared_at", "automation_enabled_at"):
        if value is not None:
            try:
                parsed = datetime.fromisoformat(str(value))
            except ValueError as exc:
                raise ValueError("invalid timestamp") from exc
            if parsed.tzinfo is None:
                raise ValueError("timestamp must include a timezone")
    elif key == "retention_days":
        if value not in RETENTION_CHOICES:
            raise ValueError("invalid retention period")
    elif key == "max_concurrent_downloads":
        if value not in CONCURRENCY_CHOICES:
            raise ValueError("concurrent downloads must be between 1 and 4")
    else:
        raise ValueError(f"unknown setting {key!r}")
    return value


def next_choice(choices: tuple, current: Any) -> Any:
    try:
        return choices[(choices.index(current) + 1) % len(choices)]
    except ValueError:
        return choices[0]


class SettingsService:
    def __init__(self, repo: SettingsRepository, defaults: AppSettings) -> None:
        self._repo = repo
        self._defaults = defaults
        self._current = defaults

    @property
    def current(self) -> AppSettings:
        return self._current

    async def load(self) -> AppSettings:
        stored = await self._repo.all()
        known = {f.name for f in fields(AppSettings)}
        values: dict[str, Any] = {}
        for key, value in stored.items():
            if key not in known:
                continue
            try:
                values[key] = validate_setting(key, value)
            except ValueError:
                continue  # ignore corrupt/obsolete values, fall back to default
        self._current = replace(self._defaults, **values)
        return self._current

    async def update(self, **changes: Any) -> AppSettings:
        for key, value in changes.items():
            validate_setting(key, value)
        await self._repo.set_many(changes)
        self._current = replace(self._current, **changes)
        return self._current

    def as_dict(self) -> dict[str, Any]:
        return asdict(self._current)
