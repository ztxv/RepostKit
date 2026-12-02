"""Mini App authentication: Telegram ``initData`` verification, sessions and signed media URLs.

Identity is proven only by Telegram's signature over the raw ``initData`` string
(https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app):

    secret_key = HMAC_SHA256(key="WebAppData", msg=bot_token)
    hash       = hex(HMAC_SHA256(key=secret_key, msg=data_check_string))

where ``data_check_string`` is every received field except ``hash``, sorted by key and
joined as ``key=value`` lines. The client-side ``initDataUnsafe`` object is never trusted.

After verification the owner receives a short-lived random session token (kept in memory
only: a restart signs everyone out and the Mini App silently re-authenticates with fresh
``initData``). Media elements (``<video>``, ``<img>``) can't send headers, so files are
served through short-lived HMAC-signed URLs scoped to one media item and one variant.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass
from urllib.parse import parse_qsl

INIT_DATA_MAX_AGE = 24 * 3600  # how old a Telegram launch may be when exchanged for a session
SESSION_TTL = 12 * 3600
MAX_SESSIONS = 32
CLOCK_SKEW = 60
MAX_INIT_DATA_LENGTH = 8192


class AuthError(Exception):
    """Authentication failed. ``code`` is a stable machine-readable reason."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class TelegramUser:
    id: int
    first_name: str
    username: str | None
    language_code: str | None


@dataclass(frozen=True)
class InitData:
    user: TelegramUser
    auth_date: int
    start_param: str | None


def _secret_key(bot_token: str) -> bytes:
    return hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()


def sign_init_data(fields: dict[str, str], bot_token: str) -> str:
    """Build a signed initData string (used by tests and the local development server)."""
    from urllib.parse import urlencode

    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    digest = hmac.new(_secret_key(bot_token), check.encode(), hashlib.sha256).hexdigest()
    return urlencode({**fields, "hash": digest})


def verify_init_data(
    init_data: str,
    bot_token: str,
    *,
    max_age: int = INIT_DATA_MAX_AGE,
    now: float | None = None,
) -> InitData:
    """Verify Telegram's signature and freshness. Raises AuthError; never trusts unsigned data."""
    if not isinstance(init_data, str) or not init_data or len(init_data) > MAX_INIT_DATA_LENGTH:
        raise AuthError("invalid_init_data", "Missing or malformed Telegram launch data.")
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        raise AuthError("invalid_init_data", "Malformed Telegram launch data.") from None
    fields: dict[str, str] = {}
    for key, value in pairs:
        if key in fields:
            raise AuthError("invalid_init_data", "Duplicate field in Telegram launch data.")
        fields[key] = value
    received = fields.pop("hash", None)
    if not received or len(received) != 64:
        raise AuthError("invalid_signature", "Telegram launch data is not signed.")
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    expected = hmac.new(_secret_key(bot_token), check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected.encode(), received.lower().encode()):
        raise AuthError("invalid_signature", "Telegram launch data signature is invalid.")

    # Only signed data is inspected from here on.
    try:
        auth_date = int(fields.get("auth_date", ""))
    except ValueError:
        raise AuthError("invalid_init_data", "Telegram launch data has no valid date.") from None
    current = time.time() if now is None else now
    if auth_date > current + CLOCK_SKEW:
        raise AuthError("invalid_init_data", "Telegram launch data is dated in the future.")
    if current - auth_date > max_age:
        raise AuthError(
            "expired", "This Mini App session has expired. Close RepostKit and open it again."
        )
    try:
        raw_user = json.loads(fields.get("user", ""))
        user = TelegramUser(
            id=int(raw_user["id"]),
            first_name=str(raw_user.get("first_name") or "")[:64],
            username=(str(raw_user["username"])[:64] if raw_user.get("username") else None),
            language_code=(
                str(raw_user["language_code"])[:16] if raw_user.get("language_code") else None
            ),
        )
        is_bot = bool(raw_user.get("is_bot", False))
    except (ValueError, KeyError, TypeError):
        raise AuthError("invalid_init_data", "Telegram launch data has no user.") from None
    if is_bot or user.id <= 0:
        raise AuthError("forbidden", "This account can't use RepostKit.")
    start_param = fields.get("start_param") or None
    return InitData(user=user, auth_date=auth_date, start_param=start_param)


@dataclass
class Session:
    token: str
    user_id: int
    first_name: str
    created_at: float
    expires_at: float


class SessionStore:
    """In-memory sessions (a single owner rarely has more than a couple of devices)."""

    def __init__(self, ttl: int = SESSION_TTL, max_sessions: int = MAX_SESSIONS) -> None:
        self.ttl = ttl
        self.max_sessions = max_sessions
        self._sessions: dict[str, Session] = {}

    def create(self, user: TelegramUser, now: float | None = None) -> Session:
        current = time.time() if now is None else now
        self._purge(current)
        while len(self._sessions) >= self.max_sessions:
            oldest = min(self._sessions.values(), key=lambda s: s.created_at)
            self._sessions.pop(oldest.token, None)
        token = secrets.token_urlsafe(32)
        session = Session(token, user.id, user.first_name, current, current + self.ttl)
        self._sessions[token] = session
        return session

    def get(self, token: str | None, now: float | None = None) -> Session | None:
        if not token or len(token) > 128:
            return None
        session = self._sessions.get(token)
        if session is None:
            return None
        if session.expires_at <= (time.time() if now is None else now):
            self._sessions.pop(token, None)
            return None
        return session

    def revoke(self, token: str) -> None:
        self._sessions.pop(token, None)

    def revoke_user(self, user_id: int) -> None:
        for token in [t for t, s in self._sessions.items() if s.user_id == user_id]:
            self._sessions.pop(token, None)

    def _purge(self, now: float) -> None:
        for token in [t for t, s in self._sessions.items() if s.expires_at <= now]:
            self._sessions.pop(token, None)

    def __len__(self) -> int:
        return len(self._sessions)


MEDIA_VARIANTS = ("thumb", "poster", "original", "preview")
URL_BUCKET = 1800  # signed URLs are stable for 30 min (browser cache friendly), valid ≤ 60 min


class MediaSigner:
    """Short-lived, per-item, per-variant signatures for media URLs."""

    def __init__(self, secret: bytes | None = None) -> None:
        self._secret = secret or secrets.token_bytes(32)

    def _mac(self, media_id: int, variant: str, expires: int, download: bool) -> str:
        msg = f"{media_id}:{variant}:{expires}:{int(download)}".encode()
        return hmac.new(self._secret, msg, hashlib.sha256).hexdigest()[:40]

    def url(
        self, media_id: int, variant: str, *, download: bool = False, now: float | None = None
    ) -> str:
        if variant not in MEDIA_VARIANTS:
            raise ValueError(f"unknown media variant {variant!r}")
        current = int(time.time() if now is None else now)
        expires = (current // URL_BUCKET + 2) * URL_BUCKET
        sig = self._mac(media_id, variant, expires, download)
        query = f"e={expires}&s={sig}" + ("&d=1" if download else "")
        return f"api/files/{media_id}/{variant}?{query}"

    def verify(
        self,
        media_id: int,
        variant: str,
        expires: str | None,
        signature: str | None,
        download: bool,
        now: float | None = None,
    ) -> bool:
        if variant not in MEDIA_VARIANTS or not expires or not signature:
            return False
        try:
            exp = int(expires)
        except ValueError:
            return False
        current = time.time() if now is None else now
        if exp < current or exp > current + 3 * URL_BUCKET:
            return False
        expected = self._mac(media_id, variant, exp, download)
        return hmac.compare_digest(expected.encode(), signature.encode())
