"""Deployment configuration loaded from environment variables / .env.

Only deployment-level and security-sensitive values live here. Everyday preferences
(quality, captions, reminders, retention, ...) are stored in SQLite and edited from
Telegram — see ``app.services.settings``.
"""

from __future__ import annotations

import re
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

TOKEN_RE = re.compile(r"^\d{5,20}:[A-Za-z0-9_-]{30,}$")
LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}


class ConfigError(Exception):
    """Raised with a human-readable explanation when configuration is invalid."""


class Config(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    # Required
    telegram_bot_token: SecretStr
    telegram_owner_id: str

    # General
    tz: str = "UTC"
    data_dir: Path = Path("./data")
    log_level: str = "INFO"
    max_concurrent_downloads: int = Field(2, ge=1, le=4)

    # Telegram transport
    telegram_api_base_url: str | None = None
    telegram_upload_limit_mb: int = Field(50, ge=1, le=2000)

    # Acquisition / processing limits
    max_file_size_mb: int = Field(500, ge=1, le=4000)
    download_timeout_seconds: int = Field(300, ge=30, le=3600)
    processing_timeout_seconds: int = Field(600, ge=30, le=7200)

    # Optional tool locations / credentials
    ffmpeg_path: str | None = None
    ffprobe_path: str | None = None
    ytdlp_cookies_file: Path | None = None

    @field_validator("telegram_bot_token")
    @classmethod
    def _check_token(cls, value: SecretStr) -> SecretStr:
        if not TOKEN_RE.match(value.get_secret_value().strip()):
            raise ValueError(
                "does not look like a BotFather token (expected something like 123456789:AA...)"
            )
        return SecretStr(value.get_secret_value().strip())

    @field_validator("telegram_owner_id")
    @classmethod
    def _check_owner(cls, value: str) -> str:
        parse_owner_ids(value)
        return value

    @field_validator("tz")
    @classmethod
    def _check_tz(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(
                f"unknown time zone {value!r} (use an IANA name such as UTC or Europe/London)"
            ) from exc
        return value

    @field_validator("log_level")
    @classmethod
    def _check_level(cls, value: str) -> str:
        level = value.upper()
        if level not in LOG_LEVELS:
            raise ValueError(f"must be one of {', '.join(sorted(LOG_LEVELS))}")
        return level

    @field_validator("telegram_api_base_url")
    @classmethod
    def _check_api(cls, value: str | None) -> str | None:
        if value and not re.match(r"^https?://[^\s/]+", value):
            raise ValueError("must be an http(s) URL such as http://localhost:8081")
        return value.rstrip("/") if value else None

    @property
    def owner_ids(self) -> frozenset[int]:
        return parse_owner_ids(self.telegram_owner_id)

    @property
    def upload_limit_bytes(self) -> int:
        return self.telegram_upload_limit_mb * 1024 * 1024

    @property
    def max_file_size_bytes(self) -> int:
        return self.max_file_size_mb * 1024 * 1024

    @property
    def secret_values(self) -> list[str]:
        """Values that must never appear in logs or diagnostic exports."""
        return [self.telegram_bot_token.get_secret_value()]


def parse_owner_ids(raw: str) -> frozenset[int]:
    parts = [p for p in re.split(r"[\s,;]+", str(raw).strip()) if p]
    if not parts:
        raise ValueError("must contain at least one numeric Telegram user ID")
    ids: set[int] = set()
    for part in parts:
        if not re.fullmatch(r"\d{1,20}", part):
            raise ValueError(
                f"{part!r} is not a numeric Telegram user ID (send /start to the bot to see yours)"
            )
        ids.add(int(part))
    return frozenset(ids)


_FRIENDLY = {
    "telegram_bot_token": "TELEGRAM_BOT_TOKEN",
    "telegram_owner_id": "TELEGRAM_OWNER_ID",
}


def load_config(**overrides: object) -> Config:
    """Load configuration, converting validation errors into actionable messages."""
    try:
        return Config(**overrides)  # type: ignore[arg-type]
    except ValidationError as exc:
        lines = ["RepostKit configuration is invalid:"]
        for err in exc.errors():
            field = str(err["loc"][0]) if err["loc"] else "?"
            env = _FRIENDLY.get(field, field.upper())
            if err["type"] == "missing":
                lines.append(f"  - {env} is not set.")
            else:
                msg = str(err["msg"]).removeprefix("Value error, ")
                lines.append(f"  - {env}: {msg}")
        lines.append("")
        lines.append(
            "Copy .env.example to .env and fill in the values (see README › Configuration)."
        )
        raise ConfigError("\n".join(lines)) from None
