"""V2.3: absolute times are stored in UTC and shown in the configured IANA zone.

Covers the Classic dashboard formatter (``fmt_local``/``fmt_date``), daylight saving time,
midnight date boundaries, relative countdowns and round trips through the reminder parser.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.utils.timeutil import fmt_ago, fmt_date, fmt_local, from_iso, parse_when, to_iso

NY = ZoneInfo("America/New_York")


def utc(*args: int) -> datetime:
    return datetime(*args, tzinfo=UTC)


def test_evening_publication_is_shown_on_the_local_day() -> None:
    # The reported case: published 9:38 PM on Dec 3 in New York, stored as 02:38 UTC Dec 4.
    stored = to_iso(utc(2026, 12, 4, 2, 38))
    assert stored == "2026-12-04T02:38:00+00:00"  # storage stays UTC
    shown = fmt_local(from_iso(stored), NY)
    assert shown == "Thu 3 Dec, 9:38 PM"
    assert fmt_local(from_iso(stored), ZoneInfo("UTC")) == "Fri 4 Dec, 2:38 AM"
    assert fmt_date(from_iso(stored), NY) == "December 3, 2026"


@pytest.mark.parametrize(
    ("instant", "expected"),
    [
        (utc(2026, 1, 15, 17, 0), "Thu 15 Jan, 12:00 PM"),  # EST, UTC-5
        (utc(2026, 7, 15, 17, 0), "Wed 15 Jul, 1:00 PM"),  # EDT, UTC-4
        (utc(2026, 3, 8, 6, 59), "Sun 8 Mar, 1:59 AM"),  # just before spring-forward
        (utc(2026, 3, 8, 7, 0), "Sun 8 Mar, 3:00 AM"),  # 2:00 EST becomes 3:00 EDT
        (utc(2026, 11, 1, 5, 59), "Sun 1 Nov, 1:59 AM"),  # EDT, before fall-back
        (utc(2026, 11, 1, 6, 0), "Sun 1 Nov, 1:00 AM"),  # EST again
    ],
)
def test_daylight_saving_time_is_applied_from_the_zone_name(
    instant: datetime, expected: str
) -> None:
    assert fmt_local(instant, NY) == expected


def test_midnight_boundary_uses_the_local_calendar_date() -> None:
    assert fmt_local(utc(2026, 12, 4, 4, 59), NY) == "Thu 3 Dec, 11:59 PM"
    assert fmt_local(utc(2026, 12, 4, 5, 0), NY) == "Fri 4 Dec, 12:00 AM"
    assert fmt_date(utc(2026, 12, 4, 4, 59), NY) == "December 3, 2026"
    assert fmt_date(utc(2026, 12, 4, 5, 0), NY) == "December 4, 2026"


def test_reminder_round_trip_converts_exactly_once() -> None:
    now = utc(2026, 12, 3, 22, 0)  # 5:00 PM in New York
    when = parse_when("today 21:38", NY, now=now)
    assert when == utc(2026, 12, 4, 2, 38)  # stored as UTC
    assert fmt_local(when, NY) == "Thu 3 Dec, 9:38 PM"  # shown back as typed
    summer = parse_when("2027-07-04 21:38", NY, now=now)
    assert summer == utc(2027, 7, 5, 1, 38)  # EDT offset chosen for that date
    assert fmt_local(summer, NY) == "Sun 4 Jul, 9:38 PM"


def test_relative_countdowns_do_not_depend_on_the_display_zone() -> None:
    now = utc(2026, 12, 4, 2, 0)
    due = now + timedelta(minutes=56)
    when = parse_when("+56m", NY, now=now)
    assert when == due == parse_when("+56m", ZoneInfo("Asia/Kolkata"), now=now)
    assert fmt_ago(now - timedelta(minutes=5), now=now) == "5 min ago"
