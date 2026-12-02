"""Text helpers: HTML escaping, sanitising external metadata and human-friendly formatting."""

from __future__ import annotations

import html
import re

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f​-‏‪-‮⁦-⁩]")
_TAG_RE = re.compile(r"<[^>]+>")


def esc(value: object) -> str:
    """Escape any value for Telegram HTML parse mode."""
    return html.escape("" if value is None else str(value), quote=True)


def clean_text(value: str | None, max_len: int | None = None) -> str:
    """Strip control / bidi-override characters from untrusted metadata."""
    if not value:
        return ""
    text = _CONTROL_RE.sub("", str(value)).replace("\r\n", "\n").replace("\r", "\n").strip()
    if max_len is not None and len(text) > max_len:
        text = text[: max_len - 1].rstrip() + "…"
    return text


def truncate(value: str, max_len: int) -> str:
    if len(value) <= max_len:
        return value
    if max_len <= 1:
        return value[:max_len]
    return value[: max_len - 1].rstrip() + "…"


def tg_len(value: str) -> int:
    """Length as Telegram counts it (UTF-16 code units)."""
    return len(value.encode("utf-16-le")) // 2


def visible_len(html_text: str) -> int:
    """Telegram-visible length of an HTML-formatted message (tags removed, entities decoded)."""
    return tg_len(html.unescape(_TAG_RE.sub("", html_text)))


def fmt_duration(seconds: float | None) -> str:
    if seconds is None or seconds < 0:
        return "unknown"
    total = round(seconds)
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def fmt_size(num_bytes: int | float | None) -> str:
    if num_bytes is None:
        return "unknown"
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"  # pragma: no cover


def fmt_resolution(width: int | None, height: int | None) -> str:
    if not width or not height:
        return "unknown"
    return f"{width} × {height}"


def progress_bar(fraction: float, width: int = 10) -> str:
    fraction = max(0.0, min(1.0, fraction))
    filled = round(fraction * width)
    return "▰" * filled + "▱" * (width - filled)
