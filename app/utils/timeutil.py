"""Time helpers.

All persisted timestamps are UTC ISO-8601 strings; display uses the configured zone.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo


def utcnow() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def to_iso(dt: datetime) -> str:
    if dt.tzinfo is None:
        raise ValueError("naive datetimes are not allowed")
    return dt.astimezone(UTC).replace(microsecond=0).isoformat()


def now_iso() -> str:
    return to_iso(utcnow())


def from_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def fmt_local(dt: datetime | None, tz: ZoneInfo, with_year: bool = False) -> str:
    """Format as e.g. ``Tue 2 Dec, 12:00 PM`` in the given zone (portable, no %-d)."""
    if dt is None:
        return "—"
    local = dt.astimezone(tz)
    hour = local.hour % 12 or 12
    ampm = "AM" if local.hour < 12 else "PM"
    year = f" {local.year}" if with_year else ""
    return f"{local:%a} {local.day} {local:%b}{year}, {hour}:{local.minute:02d} {ampm}"


def fmt_date(dt: datetime | None, tz: ZoneInfo) -> str:
    if dt is None:
        return "—"
    local = dt.astimezone(tz)
    return f"{local:%B} {local.day}, {local.year}"


def fmt_ago(dt: datetime | None, now: datetime | None = None) -> str:
    if dt is None:
        return "never"
    seconds = int(((now or utcnow()) - dt).total_seconds())
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{seconds // 60} min ago"
    if seconds < 86400:
        return f"{seconds // 3600} h ago"
    return f"{seconds // 86400} d ago"


_REL_RE = re.compile(r"^(?:in\s+)?\+?\s*(\d{1,4})\s*(m|min|mins|minutes?|h|hr|hrs|hours?|d|days?)$")
_TIME_RE = re.compile(r"^(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm)?$")
_DATE_RE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")


def _parse_clock(text: str) -> time:
    m = _TIME_RE.match(text)
    if not m:
        raise ValueError(f"can't read the time {text!r}")
    hour, minute, ampm = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if ampm:
        if not 1 <= hour <= 12:
            raise ValueError("12-hour times must use hours 1–12")
        hour = hour % 12 + (12 if ampm == "pm" else 0)
    elif m.group(2) is None:
        raise ValueError("include minutes (e.g. 18:00) or am/pm (e.g. 6pm)")
    if hour > 23 or minute > 59:
        raise ValueError("that time doesn't exist")
    return time(hour, minute)


def _localize(day: date, clock: time, tz: ZoneInfo) -> datetime:
    """A wall-clock time in ``tz``, DST-safe.

    * Ambiguous times (the repeated hour when clocks fall back) resolve to the **first**
      occurrence (``fold=0``).
    * Nonexistent times (the skipped hour when clocks spring forward) shift **forward** by
      the gap — 02:30 on a spring-forward night in New York becomes 03:30 EDT.

    The result is normalized through UTC so its offset is always a real one.
    """
    naive = datetime.combine(day, clock, tzinfo=tz)
    return naive.astimezone(UTC).astimezone(tz)


def parse_when(text: str, tz: ZoneInfo, now: datetime | None = None) -> datetime:
    """Parse a user-entered posting time and return it in UTC.

    Accepted forms (interpreted in ``tz``)::

        18:00 | 6pm | 6:30 pm           next occurrence of that time
        today 18:00 | tomorrow 9am      explicit day
        2026-12-24 18:00                full date
        +2h | in 30m | +1d              relative
    """
    now = (now or utcnow()).astimezone(UTC)
    raw = " ".join(text.strip().lower().split())
    if not raw:
        raise ValueError("empty time")

    rel = _REL_RE.match(raw)
    if rel:
        amount, unit = int(rel.group(1)), rel.group(2)[0]
        delta = {
            "m": timedelta(minutes=amount),
            "h": timedelta(hours=amount),
            "d": timedelta(days=amount),
        }[unit]
        if delta <= timedelta(0) or delta > timedelta(days=366):
            raise ValueError("relative times must be between 1 minute and 1 year")
        return (now + delta).replace(second=0)

    local_now = now.astimezone(tz)
    parts = raw.split(" ", 1)
    if parts[0] in ("today", "tomorrow"):
        if len(parts) < 2:
            raise ValueError("add a time, e.g. 'tomorrow 9am'")
        day = local_now.date() + timedelta(days=1 if parts[0] == "tomorrow" else 0)
        result = _localize(day, _parse_clock(parts[1]), tz)
    elif _DATE_RE.match(parts[0]):
        y, mo, d = (int(x) for x in _DATE_RE.match(parts[0]).groups())  # type: ignore[union-attr]
        try:
            day = date(y, mo, d)
        except ValueError as exc:
            raise ValueError("that date doesn't exist") from exc
        clock = _parse_clock(parts[1]) if len(parts) > 1 else time(12, 0)
        result = _localize(day, clock, tz)
    else:
        clock = _parse_clock(raw)
        result = _localize(local_now.date(), clock, tz)
        if result <= local_now:
            result = _localize(local_now.date() + timedelta(days=1), clock, tz)

    result_utc = result.astimezone(UTC)
    if result_utc <= now:
        raise ValueError("that time is in the past")
    if result_utc - now > timedelta(days=366):
        raise ValueError("please schedule within the next year")
    return result_utc


def next_local_time(
    tz: ZoneInfo, hour: int, minute: int = 0, now: datetime | None = None
) -> datetime:
    """Next occurrence of hour:minute in ``tz`` (today if still ahead, else tomorrow), as UTC."""
    now = (now or utcnow()).astimezone(UTC)
    local_now = now.astimezone(tz)
    candidate = _localize(local_now.date(), time(hour, minute), tz)
    if candidate <= local_now:
        candidate = _localize(local_now.date() + timedelta(days=1), time(hour, minute), tz)
    return candidate.astimezone(UTC)


def tomorrow_at(tz: ZoneInfo, hour: int, minute: int = 0, now: datetime | None = None) -> datetime:
    now = (now or utcnow()).astimezone(UTC)
    local_now = now.astimezone(tz)
    return _localize(local_now.date() + timedelta(days=1), time(hour, minute), tz).astimezone(UTC)
