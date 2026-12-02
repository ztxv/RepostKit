"""Configuration validation, credential redaction and time parsing (unit tests)."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from app.config import ConfigError, load_config, parse_owner_ids
from app.utils.redact import redact
from app.utils.timeutil import fmt_local, next_local_time, parse_when, tomorrow_at

TOKEN = "123456789:AAEhBP0av28mDdTEST-TOKEN-abcdefghijklmnop"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    for key in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_OWNER_ID", "TZ", "DATA_DIR", "LOG_LEVEL"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.chdir(tmp_path)  # no stray .env file


def test_config_requires_token_and_owner():
    with pytest.raises(ConfigError) as exc:
        load_config()
    text = str(exc.value)
    assert "TELEGRAM_BOT_TOKEN is not set" in text
    assert "TELEGRAM_OWNER_ID is not set" in text
    assert ".env.example" in text


def test_config_loads_from_env(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_OWNER_ID", "111, 222")
    monkeypatch.setenv("TZ", "Europe/London")
    cfg = load_config()
    assert cfg.owner_ids == frozenset({111, 222})
    assert cfg.tz == "Europe/London"
    assert cfg.upload_limit_bytes == 50 * 1024 * 1024


def test_config_rejects_bad_values(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "not-a-token")
    monkeypatch.setenv("TELEGRAM_OWNER_ID", "@me")
    monkeypatch.setenv("TZ", "Mars/Olympus")
    with pytest.raises(ConfigError) as exc:
        load_config()
    text = str(exc.value)
    assert "TELEGRAM_BOT_TOKEN" in text and "TELEGRAM_OWNER_ID" in text and "TZ" in text
    assert "not-a-token" not in text  # never echo the (possibly real) token back


def test_parse_owner_ids():
    assert parse_owner_ids("1 2,3;4") == frozenset({1, 2, 3, 4})
    with pytest.raises(ValueError):
        parse_owner_ids("")


# ---- redaction ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        (f"POST https://api.telegram.org/bot{TOKEN}/sendMessage", "AAEhBP0av28mDd"),
        ("Authorization: Bearer abc.def.ghi", "abc.def.ghi"),
        ("headers={'Authorization': 'OAuth EAAG123secret'}", "EAAG123secret"),
        ("Cookie: sessionid=987654321%3Aabc; csrftoken=xyz", "987654321%3Aabc"),
        ("Set-Cookie: sid_tt=deadbeefcafe; Path=/", "deadbeefcafe"),
        ("GET /media?access_token=EAABsecret123&fields=id", "EAABsecret123"),
        ('{"password": "hunter2hunter2"}', "hunter2hunter2"),
        (
            ".instagram.com\tTRUE\t/\tTRUE\t1999999999\tsessionid\t12345%3AsecretValue",
            "secretValue",
        ),
    ],
)
def test_redaction_removes_credentials(text, secret):
    out = redact(text)
    assert secret not in out
    assert "redacted" in out


def test_redaction_exact_secret_and_paths(tmp_path):
    data = tmp_path / "data"
    text = f"token=xyz value MYSECRETVALUE at {data}/media/originals/x.mp4"
    out = redact(text, ["MYSECRETVALUE"], paths=[(data, "<DATA_DIR>")])
    assert "MYSECRETVALUE" not in out
    assert "<DATA_DIR>/media/originals/x.mp4" in out


def test_redaction_keeps_ordinary_text():
    text = "ERROR: [TikTok] 7301234567890123456: Unable to extract webpage video data"
    assert redact(text) == text


# ---- time parsing ------------------------------------------------------------------------

NOW = datetime(2026, 3, 28, 22, 30, tzinfo=UTC)  # Saturday before UK DST switch


def test_parse_clock_next_occurrence_in_zone():
    tz = ZoneInfo("Asia/Karachi")  # UTC+5 → local now is 03:30 on the 29th
    when = parse_when("18:00", tz, NOW)
    assert when.astimezone(tz).hour == 18
    assert when.astimezone(tz).day == 29
    assert when == datetime(2026, 3, 29, 13, 0, tzinfo=UTC)


def test_parse_clock_rolls_to_tomorrow_when_past():
    tz = ZoneInfo("UTC")
    assert parse_when("21:00", tz, NOW) == datetime(2026, 3, 29, 21, 0, tzinfo=UTC)


def test_parse_12h_relative_and_dates():
    tz = ZoneInfo("UTC")
    assert parse_when("tomorrow 9am", tz, NOW) == datetime(2026, 3, 29, 9, 0, tzinfo=UTC)
    assert parse_when("6:30 pm", tz, NOW) == datetime(2026, 3, 29, 18, 30, tzinfo=UTC)
    assert parse_when("+2h", tz, NOW) == datetime(2026, 3, 29, 0, 30, tzinfo=UTC)
    assert parse_when("in 30m", tz, NOW) == datetime(2026, 3, 28, 23, 0, tzinfo=UTC)
    assert parse_when("2026-12-24 18:00", tz, NOW) == datetime(2026, 12, 24, 18, 0, tzinfo=UTC)


def test_parse_respects_dst():
    tz = ZoneInfo("Europe/London")  # clocks go forward 29 Mar 2026 01:00 UTC
    when = parse_when("tomorrow 12:00", tz, NOW)
    assert when == datetime(2026, 3, 29, 11, 0, tzinfo=UTC)  # BST = UTC+1


@pytest.mark.parametrize(
    "text", ["", "yesterday", "25:00", "2026-02-30 10:00", "2020-01-01 10:00", "13pm", "18"]
)
def test_parse_rejects_invalid(text):
    with pytest.raises(ValueError):
        parse_when(text, ZoneInfo("UTC"), NOW)


def test_quick_schedule_helpers():
    tz = ZoneInfo("UTC")
    assert next_local_time(tz, 20, now=NOW) == datetime(2026, 3, 29, 20, 0, tzinfo=UTC)
    assert next_local_time(tz, 23, now=NOW) == datetime(2026, 3, 28, 23, 0, tzinfo=UTC)
    assert tomorrow_at(tz, 9, now=NOW) == datetime(2026, 3, 29, 9, 0, tzinfo=UTC)
    assert fmt_local(datetime(2026, 12, 2, 12, 0, tzinfo=UTC), tz) == "Wed 2 Dec, 12:00 PM"
