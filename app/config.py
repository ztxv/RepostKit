"""Deployment configuration loaded from environment variables / .env.

Only deployment-level and security-sensitive values live here. Everyday preferences
(quality, captions, reminders, retention, ...) are stored in SQLite and edited from
Telegram — see ``app.services.settings``.
"""

from __future__ import annotations

import ipaddress
import re
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit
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

    # Optional: official Instagram publishing (V1.1). RepostKit works fully without these.
    instagram_access_token: SecretStr | None = None
    instagram_user_id: str | None = None
    instagram_login_type: str = "facebook"
    instagram_api_version: str = "v27.0"
    instagram_token_expires_at: date | None = None
    instagram_share_to_feed: bool = True

    # Optional: Telegram Mini App (V2). Disabled by default — the classic bot needs no
    # HTTP service. When enabled, an authenticated web server runs inside the same process.
    mini_app_enabled: bool = False
    mini_app_public_url: str | None = None
    mini_app_host: str = "127.0.0.1"
    mini_app_port: int = Field(8080, ge=1, le=65535)

    @field_validator("mini_app_public_url")
    @classmethod
    def _check_mini_app_url(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None  # an empty MINI_APP_PUBLIC_URL= line means "not set"
        value = value.strip()
        parts = urlsplit(value)
        if _is_local_host(parts.hostname):
            raise ValueError(
                "is a local address, but Telegram needs the PUBLIC https:// address of your "
                "tunnel (for example https://abc-123.trycloudflare.com). Leave "
                "MINI_APP_PUBLIC_URL empty, start the tunnel pointing at "
                "http://127.0.0.1:8080, then paste the https address it prints here "
                "(see docs/MINI_APP.md)"
            )
        if parts.scheme != "https" or not parts.hostname:
            raise ValueError(
                "must be a public https:// URL (Telegram only opens Mini Apps over HTTPS), "
                "e.g. https://repostkit.example.com"
            )
        if parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError("must not contain credentials, a query string or a fragment")
        try:
            port = parts.port
        except ValueError:
            raise ValueError("has an invalid port") from None
        # Browsers send a lowercase Origin without the default port: normalise to match.
        host = parts.hostname + (f":{port}" if port and port != 443 else "")
        return f"https://{host}{parts.path.rstrip('/')}/"

    @field_validator("mini_app_host")
    @classmethod
    def _check_mini_app_host(cls, value: str) -> str:
        value = value.strip()
        if not re.fullmatch(r"[A-Za-z0-9.:\-\[\]]{1,255}", value):
            raise ValueError("must be a host name or IP address such as 127.0.0.1")
        return value

    @field_validator("instagram_user_id")
    @classmethod
    def _check_ig_user(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not re.fullmatch(r"\d{5,30}", value):
            raise ValueError(
                "must be the numeric Instagram professional account ID (see "
                "docs/INSTAGRAM_PUBLISHING.md), not a @username"
            )
        return value

    @field_validator("instagram_access_token")
    @classmethod
    def _check_ig_token(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        token = value.get_secret_value().strip()
        if len(token) < 20 or not re.fullmatch(r"[A-Za-z0-9_\-|.]+", token):
            raise ValueError("does not look like a Meta access token")
        return SecretStr(token)

    @field_validator("instagram_login_type")
    @classmethod
    def _check_ig_login(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in ("facebook", "instagram"):
            raise ValueError("must be 'facebook' (recommended) or 'instagram'")
        return value

    @field_validator("instagram_api_version")
    @classmethod
    def _check_ig_version(cls, value: str) -> str:
        if not re.fullmatch(r"v\d{1,3}\.\d", value.strip()):
            raise ValueError("must look like v27.0")
        return value.strip()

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
    def instagram_configured(self) -> bool:
        return bool(self.instagram_access_token and self.instagram_user_id)

    @property
    def instagram_partially_configured(self) -> bool:
        return bool(self.instagram_access_token) != bool(self.instagram_user_id)

    @property
    def mini_app_url(self) -> str | None:
        """The HTTPS URL Telegram opens, when the Mini App is enabled and reachable."""
        return self.mini_app_public_url if self.mini_app_enabled else None

    @property
    def mini_app_origin(self) -> str | None:
        if not self.mini_app_public_url:
            return None
        parts = urlsplit(self.mini_app_public_url)
        return f"{parts.scheme}://{parts.netloc}"

    @property
    def secret_values(self) -> list[str]:
        """Values that must never appear in logs or diagnostic exports."""
        values = [self.telegram_bot_token.get_secret_value()]
        if self.instagram_access_token:
            values.append(self.instagram_access_token.get_secret_value())
        return values


def _is_local_host(host: str | None) -> bool:
    """True for addresses only this machine or network can reach (Telegram can't)."""
    if not host:
        return False
    host = host.strip("[]").lower()
    if host == "localhost" or host.endswith((".localhost", ".local")):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified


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
    "instagram_access_token": "INSTAGRAM_ACCESS_TOKEN",
    "instagram_user_id": "INSTAGRAM_USER_ID",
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
