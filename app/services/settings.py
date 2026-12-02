"""Everyday preferences, editable from Telegram and persisted in SQLite."""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields, replace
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


def retention_label(days: int) -> str:
    return "Indefinitely" if days == 0 else f"{days} days"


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
    elif key in ("default_preset_id", "default_hashtag_group_id"):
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
    ):
        if not isinstance(value, bool):
            raise ValueError(f"{key} must be on/off")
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
