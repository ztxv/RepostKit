"""Credential redaction for logs, stored error details and diagnostic exports."""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path

REDACTED = "<redacted>"

_SECRET_KEYS = (
    r"access_token|refresh_token|id_token|token|api[_-]?key|apikey|secret|client_secret|"
    r"password|passwd|pwd|sessionid(?:_ss)?|sid_tt|sid_guard|csrftoken|ds_user_id|"
    r"msToken|ttwid|x-tt-params|signature|x-ig-www-claim|bearer"
)

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # Telegram bot tokens (also when embedded in API URLs: /bot123:ABC/...)
    (re.compile(r"(?<!\d)\d{6,12}:[A-Za-z0-9_-]{30,}"), "<redacted:bot-token>"),
    # Meta access tokens (Facebook "EAA…", Instagram "IGQ…"/"IGAA…"), wherever they appear
    (
        re.compile(r"\b(?:EAA[A-Za-z0-9]{20,}|IG[A-Z]{2}[A-Za-z0-9_-]{20,})"),
        "<redacted:meta-token>",
    ),
    # Authorization headers (with or without a scheme)
    (
        re.compile(
            r"(?i)(authorization[\"']?\s*[:=]\s*[\"']?)(?:(?:bearer|oauth|basic|token)\s+)?[^\s\"',;]+"
        ),
        r"\1" + REDACTED,
    ),
    # Cookie / Set-Cookie headers: drop the rest of the line
    (re.compile(r"(?i)((?:set-)?cookie[\"']?\s*[:=]\s*)[^\n]+"), r"\1" + REDACTED),
    # key=value / "key": "value" pairs with sensitive names (query strings, JSON, logs)
    (
        re.compile(rf"(?i)\b({_SECRET_KEYS})([\"']?\s*[:=]\s*[\"']?)([^\s\"'&,;}}]+)"),
        r"\1\2" + REDACTED,
    ),
    # Netscape cookie-file lines (domain \t flag \t path \t secure \t expiry \t name \t value)
    (
        re.compile(r"(?m)^(\S+\t(?:TRUE|FALSE)\t\S+\t(?:TRUE|FALSE)\t\d+\t\S+\t)\S+$"),
        r"\1" + REDACTED,
    ),
]


def redact(
    text: str | None,
    secrets: Iterable[str] = (),
    paths: Iterable[tuple[Path | str, str]] = (),
) -> str:
    """Return ``text`` with credentials and (optionally) local paths removed.

    ``secrets`` are exact values (e.g. the configured bot token) that are always replaced.
    ``paths`` maps absolute local paths to neutral placeholders such as ``<DATA_DIR>``.
    """
    if not text:
        return ""
    result = str(text)
    for secret in secrets:
        if secret and len(secret) >= 6:
            result = result.replace(secret, REDACTED)
    for pattern, replacement in _PATTERNS:
        result = pattern.sub(replacement, result)
    for raw_path, placeholder in paths:
        path = str(raw_path)
        if path and len(path) > 3:
            result = result.replace(path, placeholder)
            alt = path.replace("\\", "/")
            if alt != path:
                result = result.replace(alt, placeholder)
    return result
