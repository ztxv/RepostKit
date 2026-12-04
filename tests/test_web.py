"""Mini App backend: Telegram launch-data verification, sessions, authorisation and the API.

The HTTP tests run the real aiohttp application (middlewares included) against a
temporary database; nothing contacts Telegram or the platforms.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode
from zoneinfo import ZoneInfo

import pytest
from aiogram.utils.web_app import check_webapp_signature
from aiohttp.test_utils import TestClient, TestServer

from app.config import Config
from app.main import build_context
from app.services.storage import Storage
from app.web.auth import (
    AuthError,
    MediaSigner,
    SessionStore,
    TelegramUser,
    sign_init_data,
    verify_init_data,
)
from app.web.server import WebContext, create_web_app

TOKEN = "123456:TEST-token-for-the-mini-app-tests"
OWNER = 4242
STRANGER = 777


def init_data(
    user_id: int = OWNER,
    *,
    token: str = TOKEN,
    auth_date: int | None = None,
    extra: dict[str, str] | None = None,
    is_bot: bool = False,
) -> str:
    user: dict[str, Any] = {"id": user_id, "first_name": "Owner", "username": "owner"}
    if is_bot:
        user["is_bot"] = True
    fields = {
        "auth_date": str(int(time.time()) if auth_date is None else auth_date),
        "query_id": "AAHtest",
        "user": json.dumps(user, separators=(",", ":")),
        **(extra or {}),
    }
    return sign_init_data(fields, token)


# ---- initData verification ---------------------------------------------------------------


def test_valid_init_data_is_accepted_and_matches_aiogram() -> None:
    raw = init_data(extra={"signature": "abc123", "start_param": "media-5"})
    data = verify_init_data(raw, TOKEN)
    assert data.user.id == OWNER
    assert data.start_param == "media-5"
    # Independent cross-check with aiogram's implementation of the same algorithm.
    assert check_webapp_signature(TOKEN, raw)


def test_init_data_signed_with_another_token_is_rejected() -> None:
    raw = init_data(token="999:another-bot-token")
    assert not check_webapp_signature(TOKEN, raw)
    with pytest.raises(AuthError) as err:
        verify_init_data(raw, TOKEN)
    assert err.value.code == "invalid_signature"


def test_tampered_field_is_rejected() -> None:
    raw = init_data()
    fields = dict(parse_qsl(raw))
    user = json.loads(fields["user"])
    user["id"] = 1  # try to become someone else
    fields["user"] = json.dumps(user)
    with pytest.raises(AuthError):
        verify_init_data(urlencode(fields), TOKEN)


def test_tampered_hash_is_rejected() -> None:
    raw = init_data()
    fields = dict(parse_qsl(raw))
    fields["hash"] = "0" * 64
    with pytest.raises(AuthError):
        verify_init_data(urlencode(fields), TOKEN)


@pytest.mark.parametrize(
    "raw",
    ["", "garbage", "hash=abc", "user=%7B%7D", "auth_date=1&hash=" + "a" * 64],
)
def test_malformed_init_data_is_rejected(raw: str) -> None:
    with pytest.raises(AuthError):
        verify_init_data(raw, TOKEN)


def test_duplicate_keys_are_rejected() -> None:
    raw = init_data()
    with pytest.raises(AuthError):
        verify_init_data(raw + "&user=%7B%22id%22%3A1%7D", TOKEN)


def test_expired_and_future_launch_data_are_rejected() -> None:
    old = init_data(auth_date=int(time.time()) - 2 * 86400)
    with pytest.raises(AuthError) as err:
        verify_init_data(old, TOKEN)
    assert err.value.code == "expired"
    future = init_data(auth_date=int(time.time()) + 3600)
    with pytest.raises(AuthError):
        verify_init_data(future, TOKEN)
    # Within the configured window it's fine.
    recent = init_data(auth_date=int(time.time()) - 3600)
    assert verify_init_data(recent, TOKEN).user.id == OWNER


def test_bot_users_are_rejected() -> None:
    with pytest.raises(AuthError):
        verify_init_data(init_data(is_bot=True), TOKEN)


def test_sessions_expire_and_can_be_revoked() -> None:
    store = SessionStore(ttl=60)
    user = TelegramUser(OWNER, "Owner", None, None)
    s = store.create(user, now=1000)
    assert store.get(s.token, now=1030) is not None
    assert store.get(s.token, now=1061) is None
    s2 = store.create(user)
    store.revoke(s2.token)
    assert store.get(s2.token) is None
    assert store.get("x" * 500) is None
    assert store.get(None) is None


def test_session_store_is_bounded() -> None:
    store = SessionStore(max_sessions=3)
    user = TelegramUser(OWNER, "Owner", None, None)
    tokens = [store.create(user, now=1000 + i).token for i in range(5)]
    assert len(store) == 3
    assert store.get(tokens[0], now=1010) is None
    assert store.get(tokens[-1], now=1010) is not None


def test_media_signatures_are_per_item_variant_and_expire() -> None:
    signer = MediaSigner(b"k" * 32)
    url = signer.url(7, "original", now=1_000_000)
    q = dict(parse_qsl(url.split("?", 1)[1]))
    assert url.startswith("api/files/7/original?")
    assert signer.verify(7, "original", q["e"], q["s"], False, now=1_000_000)
    assert not signer.verify(8, "original", q["e"], q["s"], False, now=1_000_000)
    assert not signer.verify(7, "preview", q["e"], q["s"], False, now=1_000_000)
    assert not signer.verify(7, "original", q["e"], q["s"], True, now=1_000_000)
    assert not signer.verify(7, "original", q["e"], q["s"], False, now=1_000_000 + 7200)
    assert not signer.verify(7, "original", q["e"], "0" * 40, False, now=1_000_000)
    with pytest.raises(ValueError):
        signer.url(7, "../../etc/passwd")


# ---- HTTP application --------------------------------------------------------------------


class Env:
    client: TestClient
    ctx: WebContext
    token: str
    mode_changes: list[str]

    async def auth(self, user_id: int = OWNER) -> str:
        res = await self.client.post("/api/auth/session", json={"init_data": init_data(user_id)})
        assert res.status == 200, await res.text()
        return (await res.json())["token"]

    def h(self, token: str | None = None) -> dict[str, str]:
        return {"Authorization": f"Bearer {token or self.token}"}

    async def get(self, path: str, **kw: Any) -> Any:
        return await self.client.get(path, headers=self.h(), **kw)

    async def post(self, path: str, body: Any = None, **kw: Any) -> Any:
        return await self.client.post(path, json=body or {}, headers=self.h(), **kw)

    async def make_media(self, **over: Any) -> Any:
        app = self.ctx.app
        storage = app.storage
        name = storage.new_media_name(".mp4")
        path = storage.originals / name
        path.write_bytes(b"\x00\x00\x00\x18ftypmp42" + bytes(range(256)) * 40)
        n = await app.repos.media.count() + 1
        values: dict[str, Any] = {
            "platform": "tiktok",
            "source_id": f"7{n:018d}",
            "original_url": f"https://www.tiktok.com/@c/video/7{n:018d}",
            "canonical_url": f"https://www.tiktok.com/@c/video/7{n:018d}",
            "creator": "creator",
            "original_caption": "hello",
            "caption": "hello #tag",
            "duration": 5.0,
            "width": 720,
            "height": 1280,
            "file_size": path.stat().st_size,
            "video_codec": "h264",
            "audio_codec": "aac",
            "container": "mp4",
            "sha256": f"{n:064d}",
            "original_path": storage.rel(path),
        }
        values.update(over)
        return await app.repos.media.create(**values)


@pytest.fixture
async def env(tmp_path: Path):
    config = Config(
        _env_file=None,
        telegram_bot_token=TOKEN,
        telegram_owner_id=str(OWNER),
        tz="UTC",
        data_dir=tmp_path / "data",
    )
    storage = Storage(config.data_dir)
    storage.ensure_dirs()
    app = await build_context(config, storage)
    started: list[int] = []
    app.downloads.start = started.append  # never hit the network
    e = Env()
    e.mode_changes = []

    async def on_mode(mode: str) -> None:
        e.mode_changes.append(mode)

    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text(
        '<!doctype html><script src="https://telegram.org/js/telegram-web-app.js?59"></script>'
    )
    (static / "assets" / "index-abc123.js").write_text("console.log(1)")
    (static / "logo.svg").write_text("<svg/>")
    (static / "theme-boot.js").write_text("void 0")
    e.ctx = WebContext(
        app=app,
        bot_token=TOKEN,
        owner_ids=config.owner_ids,
        static_dir=static,
        on_interface_change=on_mode,
    )
    e.client = TestClient(TestServer(create_web_app(e.ctx)))
    await e.client.start_server()
    e.started = started  # type: ignore[attr-defined]
    e.token = await e.auth()
    yield e
    await e.client.close()
    await app.downloads.shutdown()
    await app.repos.db.close()


async def test_sign_in_rules(env: Env) -> None:
    c = env.client
    bad = await c.post("/api/auth/session", json={"init_data": "hash=" + "0" * 64})
    assert bad.status == 401
    assert (await bad.json())["error"]["code"] in (
        "missing_fields",
        "invalid_signature",
        "malformed",
        "invalid_init_data",
    )
    stranger = await c.post("/api/auth/session", json={"init_data": init_data(STRANGER)})
    assert stranger.status == 403
    other_bot = await c.post(
        "/api/auth/session", json={"init_data": init_data(token="1:other-bot")}
    )
    assert other_bot.status == 401
    empty = await c.post("/api/auth/session", json={})
    assert empty.status == 422
    ok = await c.post("/api/auth/session", json={"init_data": init_data()})
    body = await ok.json()
    assert ok.status == 200 and body["user"]["id"] == OWNER and len(body["token"]) > 30


async def test_knowing_a_user_id_is_not_enough(env: Env) -> None:
    # initDataUnsafe-style claims without a valid signature never authenticate.
    unsigned = urlencode({"user": json.dumps({"id": OWNER}), "auth_date": str(int(time.time()))})
    res = await env.client.post("/api/auth/session", json={"init_data": unsigned})
    assert res.status == 401
    res = await env.client.get("/api/bootstrap", headers={"X-Telegram-User-Id": str(OWNER)})
    assert res.status == 401


PROTECTED = [
    ("GET", "/api/bootstrap"),
    ("GET", "/api/sync"),
    ("GET", "/api/dashboard"),
    ("GET", "/api/media"),
    ("GET", "/api/media/1"),
    ("POST", "/api/media/1/action"),
    ("POST", "/api/media/bulk"),
    ("PUT", "/api/media/1/caption"),
    ("GET", "/api/queue"),
    ("POST", "/api/queue/1/move"),
    ("POST", "/api/jobs"),
    ("POST", "/api/links/inspect"),
    ("GET", "/api/activity"),
    ("POST", "/api/activity/dismiss-all"),
    ("POST", "/api/activity/clear"),
    ("DELETE", "/api/events/1"),
    ("GET", "/api/captions"),
    ("GET", "/api/settings"),
    ("PATCH", "/api/settings"),
    ("GET", "/api/storage"),
    ("GET", "/api/accounts"),
    ("GET", "/api/diagnostics"),
    ("DELETE", "/api/auth/session"),
]


@pytest.mark.parametrize(("method", "path"), PROTECTED)
async def test_every_api_route_requires_a_session(env: Env, method: str, path: str) -> None:
    res = await env.client.request(method, path, json={})
    assert res.status == 401, path
    res = await env.client.request(
        method, path, json={}, headers={"Authorization": "Bearer not-a-real-token"}
    )
    assert res.status == 401, path


async def test_revoked_session_and_non_owner_sessions_are_refused(env: Env) -> None:
    token = await env.auth()
    assert (await env.client.get("/api/bootstrap", headers=env.h(token))).status == 200
    res = await env.client.delete("/api/auth/session", headers=env.h(token))
    assert res.status == 200
    assert (await env.client.get("/api/bootstrap", headers=env.h(token))).status == 401
    # A session that somehow exists for a non-owner is still refused.
    rogue = env.ctx.sessions.create(TelegramUser(STRANGER, "x", None, None))
    assert (await env.client.get("/api/bootstrap", headers=env.h(rogue.token))).status == 401


async def test_cross_origin_writes_are_refused(env: Env) -> None:
    res = await env.client.post(
        "/api/jobs",
        json={"text": "https://www.tiktok.com/@a/video/7000000000000000001"},
        headers={**env.h(), "Origin": "https://evil.example"},
    )
    assert res.status == 403
    assert (await res.json())["error"]["code"] == "bad_origin"
    form = await env.client.post("/api/jobs", data="text=x", headers=env.h())
    assert form.status == 415


async def test_request_size_is_limited(env: Env) -> None:
    res = await env.client.post(
        "/api/links/inspect", data=json.dumps({"text": "a" * 100_000}),
        headers={**env.h(), "Content-Type": "application/json"},
    )  # fmt: skip
    assert res.status == 413


async def test_sign_in_is_rate_limited(env: Env) -> None:
    statuses = []
    for _ in range(25):
        res = await env.client.post("/api/auth/session", json={"init_data": "hash=" + "0" * 64})
        statuses.append(res.status)
    assert 429 in statuses


async def test_security_headers_and_static_whitelist(env: Env) -> None:
    c = env.client
    index = await c.get("/")
    assert index.status == 200
    csp = index.headers["Content-Security-Policy"]
    assert "frame-ancestors" in csp and "https://web.telegram.org" in csp
    assert "script-src 'self' https://telegram.org" in csp
    assert index.headers["X-Content-Type-Options"] == "nosniff"
    assert index.headers["Server"] == "RepostKit"
    assert (await c.get("/assets/index-abc123.js")).status == 200
    assert (await c.get("/logo.svg")).status == 200
    for path in [
        "/.env",
        "/repostkit.db",
        "/data/repostkit.db",
        "/assets/..%2f..%2fapp%2fconfig.py",
        "/assets/../index.html",
        "/api/files/1/../../../etc/passwd",
        "/media/originals/x.mp4",
        "/logs/repostkit.log",
    ]:
        res = await c.get(path)
        assert res.status in (403, 404), path
    api = await c.get("/api/health")
    assert api.headers["Cache-Control"] == "no-store"


async def test_bootstrap_never_leaks_secrets(env: Env) -> None:
    for path in ["/api/bootstrap", "/api/settings", "/api/accounts", "/api/diagnostics"]:
        res = await env.get(path)
        assert res.status == 200, path
        text = await res.text()
        assert TOKEN not in text and "TEST-token" not in text, path
        assert str(env.ctx.app.storage.root) not in text, path


async def test_media_files_need_a_valid_signature(env: Env) -> None:
    item = await env.make_media()
    c = env.client
    detail = await (await env.get(f"/api/media/{item.id}")).json()
    url = "/" + detail["playback"]["url"]
    assert "original_path" not in detail and "/" not in str(detail["id"])
    assert str(env.ctx.app.storage.root) not in json.dumps(detail)
    ok = await c.get(url)  # signed URL works without the bearer token (for <video>)
    assert ok.status == 200
    assert ok.headers["Content-Type"] == "video/mp4"
    assert ok.headers["Cache-Control"].startswith("private")
    ranged = await c.get(url, headers={"Range": "bytes=0-99"})
    assert ranged.status == 206 and len(await ranged.read()) == 100
    assert (await c.get(f"/api/files/{item.id}/original")).status == 403
    assert (await c.get(url.replace("s=", "s=0"))).status == 403
    other = await env.make_media()
    assert (await c.get(url.replace(f"/{item.id}/", f"/{other.id}/"))).status == 403
    assert (await c.get(url.replace("/original", "/preview"))).status == 403
    # Downloads need their own signature.
    assert (await c.get(url + "&d=1")).status == 403
    dl = await c.get("/" + detail["download_url"])
    assert dl.status == 200 and "attachment" in dl.headers["Content-Disposition"]


async def test_discarded_and_unsafe_files_are_not_served(env: Env) -> None:
    item = await env.make_media()
    url = "/" + env.ctx.signer.url(item.id, "original")
    await env.ctx.app.repos.db.execute(
        "UPDATE media_items SET original_path = ? WHERE id = ?", ("../../../etc/passwd", item.id)
    )
    assert (await env.client.get(url)).status == 404
    item2 = await env.make_media()
    res = await env.post(f"/api/media/{item2.id}/action", {"action": "discard"})
    assert res.status == 200
    gone = await env.client.get("/" + env.ctx.signer.url(item2.id, "original"))
    assert gone.status == 410


async def test_library_listing_pagination_and_validation(env: Env) -> None:
    for i in range(5):
        await env.make_media(creator=f"maker{i}", caption=f"caption number {i}")
    res = await env.get("/api/media?limit=2")
    page = await res.json()
    assert len(page["items"]) == 2 and page["total"] == 5 and page["next_offset"] == 2
    big = await (await env.get("/api/media?limit=100000")).json()
    assert big["limit"] == 60
    found = await (await env.get("/api/media?q=maker3")).json()
    assert [i["creator"] for i in found["items"]] == ["maker3"]
    wildcard = await (await env.get("/api/media?q=%25")).json()
    assert wildcard["total"] == 0  # LIKE wildcards are escaped
    assert (await env.get("/api/media?status=nope")).status == 422
    assert (await env.get("/api/media?platform=myspace")).status == 422
    assert (await env.get("/api/media?limit=abc")).status == 422
    assert (await env.get("/api/media/abc")).status == 404
    assert (await env.get("/api/media/999999")).status == 404


async def test_actions_follow_the_lifecycle(env: Env) -> None:
    item = await env.make_media()
    res = await env.post(f"/api/media/{item.id}/action", {"action": "approve"})
    body = await res.json()
    assert res.status == 200 and body["status"] == "APPROVED"
    assert "queue" in body["actions"] and "approve" not in body["actions"]
    # Repeating an action is idempotent (a double tap is harmless) ...
    again = await env.post(f"/api/media/{item.id}/action", {"action": "approve"})
    assert again.status == 200 and (await again.json())["status"] == "APPROVED"
    # ... but an action that isn't valid for the current status is refused.
    invalid = await env.post(f"/api/media/{item.id}/action", {"action": "restore"})
    assert invalid.status == 409
    unknown = await env.post(f"/api/media/{item.id}/action", {"action": "delete_everything"})
    assert unknown.status in (400, 409, 422)
    extra = await env.post(f"/api/media/{item.id}/action", {"action": "save", "x": 1})
    assert extra.status == 422


async def test_bulk_actions_report_each_item(env: Env) -> None:
    a = await env.make_media()
    b = await env.make_media()
    await env.post(f"/api/media/{b.id}/action", {"action": "reject"})
    res = await env.post("/api/media/bulk", {"ids": [a.id, b.id, 99999], "action": "approve"})
    body = await res.json()
    assert body["succeeded"] == 1 and body["failed"] == 2
    bad = await env.post("/api/media/bulk", {"ids": [a.id], "action": "mark_published"})
    assert bad.status == 422
    too_many = await env.post("/api/media/bulk", {"ids": list(range(1, 200)), "action": "approve"})
    assert too_many.status == 422


async def test_caption_editing(env: Env) -> None:
    item = await env.make_media()
    res = await env.client.put(
        f"/api/media/{item.id}/caption", json={"caption": "<b>new</b> caption"}, headers=env.h()
    )
    assert res.status == 200
    assert (await res.json())["caption"] == "<b>new</b> caption"  # stored as plain text
    long = await env.client.put(
        f"/api/media/{item.id}/caption", json={"caption": "x" * 5000}, headers=env.h()
    )
    assert long.status == 422


async def test_queue_reorder_with_conflict_detection(env: Env) -> None:
    items = [await env.make_media() for _ in range(3)]
    for it in items:
        await env.post(f"/api/media/{it.id}/action", {"action": "queue"})
    q = await (await env.get("/api/queue")).json()
    assert [i["id"] for i in q["items"]] == [it.id for it in items]
    last = items[2]
    res = await env.post(f"/api/queue/{last.id}/move", {"to": 1, "expected": 3})
    assert res.status == 200
    q = await (await env.get("/api/queue")).json()
    assert [i["id"] for i in q["items"]] == [items[2].id, items[0].id, items[1].id]
    stale = await env.post(f"/api/queue/{last.id}/move", {"to": 2, "expected": 3})
    assert stale.status == 409
    not_queued = await env.make_media()
    assert (await env.post(f"/api/queue/{not_queued.id}/move", {"to": 1})).status == 409


async def test_scheduling(env: Env) -> None:
    item = await env.make_media()
    await env.post(f"/api/media/{item.id}/action", {"action": "queue"})
    res = await env.client.put(
        f"/api/queue/{item.id}/schedule", json={"text": "+2h"}, headers=env.h()
    )
    body = await res.json()
    assert res.status == 200 and body["scheduled_at"]
    past = await env.client.put(
        f"/api/queue/{item.id}/schedule", json={"at": "2020-01-01T10:00:00+00:00"},
        headers=env.h(),
    )  # fmt: skip
    assert past.status == 400
    naive = await env.client.put(
        f"/api/queue/{item.id}/schedule", json={"at": "2099-01-01T10:00:00"}, headers=env.h()
    )
    assert naive.status == 400
    cleared = await env.client.put(
        f"/api/queue/{item.id}/schedule", json={"at": None}, headers=env.h()
    )
    assert (await cleared.json())["scheduled_at"] is None


async def test_job_submission_uses_the_shared_pipeline(env: Env) -> None:
    started = env.started  # type: ignore[attr-defined]
    none = await env.post("/api/jobs", {"text": "no links here"})
    assert none.status == 400 and (await none.json())["error"]["code"] == "no_link"
    unsafe = await env.post("/api/jobs", {"text": "http://127.0.0.1/admin"})
    assert unsafe.status == 400
    url = "https://www.tiktok.com/@someone/video/7000000000000000042"
    res = await env.post("/api/jobs", {"text": f"look {url}"})
    body = await res.json()
    assert res.status == 201 and len(body["jobs"]) == 1 and started == [body["jobs"][0]["id"]]
    again = await env.post("/api/jobs", {"text": url})
    assert (await again.json())["skipped"]  # already in flight: not started twice
    inspect = await env.post("/api/links/inspect", {"text": url})
    links = (await inspect.json())["links"]
    assert links[0]["platform"] == "tiktok" and links[0]["in_flight_job"] == body["jobs"][0]["id"]
    activity = await (await env.get("/api/activity")).json()
    assert activity["active"][0]["id"] == body["jobs"][0]["id"]
    assert activity["active"][0]["progress"] is None  # never invented


async def test_inspect_reports_duplicates(env: Env) -> None:
    item = await env.make_media(
        source_id="7000000000000000777",
        canonical_url="https://www.tiktok.com/@c/video/7000000000000000777",
    )
    res = await env.post(
        "/api/links/inspect", {"text": "https://www.tiktok.com/@c/video/7000000000000000777"}
    )
    assert (await res.json())["links"][0]["duplicate"]["id"] == item.id


async def test_settings_persist_and_interface_mode_switches(env: Env) -> None:
    res = await env.client.patch(
        "/api/settings",
        json={"interface_mode": "miniapp", "theme": "light", "library_view": "list"},
        headers=env.h(),
    )
    assert res.status == 200
    values = (await res.json())["values"]
    assert values["interface_mode"] == "miniapp" and values["theme"] == "light"
    assert env.mode_changes == ["miniapp"]
    # Persisted in the shared settings table (the bot reads the same values).
    s = env.ctx.app.settings
    await s.load()
    assert s.current.interface_mode == "miniapp" and s.current.library_view == "list"
    boot = await (await env.get("/api/bootstrap")).json()
    assert boot["settings"]["theme"] == "light"
    same = await env.client.patch(
        "/api/settings", json={"interface_mode": "miniapp"}, headers=env.h()
    )
    assert same.status == 200 and env.mode_changes == ["miniapp"]  # no-op: no menu change
    for bad in (
        {"interface_mode": "hologram"},
        {"theme": 5},
        {"telegram_bot_token": "x"},
        {"seeded": True},
        {},
    ):
        r = await env.client.patch("/api/settings", json=bad, headers=env.h())
        assert r.status == 422, bad


async def test_theme_family_persists_and_reaches_bootstrap(env: Env) -> None:
    """V2.5: the visual identity is a plain, validated preference shared across devices."""
    boot = await (await env.get("/api/bootstrap")).json()
    assert boot["settings"]["theme_family"] == "obsidian"  # default for new installations
    options = (await (await env.get("/api/settings")).json())["options"]["theme_family"]
    assert [o["value"] for o in options] == ["obsidian", "glacier", "studio"]
    before = env.ctx.app.settings.current
    res = await env.client.patch(
        "/api/settings", json={"theme_family": "studio", "theme": "dark"}, headers=env.h()
    )
    assert res.status == 200
    s = env.ctx.app.settings
    await s.load()
    assert s.current.theme_family == "studio" and s.current.theme == "dark"
    # Appearance never touches publishing state.
    for key in ("automation_mode", "automation_paused", "interface_mode", "timezone"):
        assert getattr(s.current, key) == getattr(before, key), key
    boot = await (await env.get("/api/bootstrap")).json()
    assert boot["settings"]["theme_family"] == "studio"
    for bad in ("neon", "", 3, None, "Obsidian"):
        r = await env.client.patch("/api/settings", json={"theme_family": bad}, headers=env.h())
        assert r.status == 422, bad


async def test_theme_boot_script_is_served_and_revalidated(env: Env) -> None:
    res = await env.client.get("/theme-boot.js")
    assert res.status == 200
    assert res.headers["Cache-Control"] == "no-cache"
    assert (await env.client.get("/theme-boot.json")).status == 404


async def test_caption_presets_crud_and_preview(env: Env) -> None:
    res = await env.post("/api/captions/presets", {"name": "Credit", "template": "{creator}!"})
    assert res.status == 201
    pid = (await res.json())["id"]
    empty = await env.post("/api/captions/presets", {"name": "X", "template": "   "})
    assert empty.status == 400
    edit = await env.client.patch(
        f"/api/captions/presets/{pid}", json={"name": "Credits"}, headers=env.h()
    )
    assert (await edit.json())["name"] == "Credits"
    preview = await env.post("/api/captions/preview", {"template": "by {creator}"})
    body = await preview.json()
    assert body["source"]["kind"] == "sample" and body["rendered"] == "by @creator_name"
    item = await env.make_media(creator="realname")
    preview = await env.post(
        "/api/captions/preview", {"template": "by {creator}", "media_id": item.id}
    )
    assert (await preview.json())["rendered"] == "by @realname"
    assert (await env.client.delete(f"/api/captions/presets/{pid}", headers=env.h())).status == 200


async def test_sync_revision_changes_after_writes(env: Env) -> None:
    first = (await (await env.get("/api/sync")).json())["rev"]
    await env.make_media()
    second = (await (await env.get("/api/sync")).json())["rev"]
    assert first != second


async def test_dashboard_reports_real_counts(env: Env) -> None:
    a = await env.make_media()
    await env.make_media()
    await env.post(f"/api/media/{a.id}/action", {"action": "approve"})
    d = await (await env.get("/api/dashboard")).json()
    assert d["counts"]["pending"] == 1 and d["counts"]["approved"] == 1
    assert d["counts"]["library"] == 2 and d["active_jobs"] == []


async def test_telegram_delivery_requires_the_bot(env: Env) -> None:
    item = await env.make_media()
    res = await env.post(f"/api/media/{item.id}/send", {"what": "video"})
    assert res.status == 503  # no bot in this process: never a fake success


async def test_instagram_publish_is_refused_when_not_configured(env: Env) -> None:
    item = await env.make_media()
    await env.post(f"/api/media/{item.id}/action", {"action": "approve"})
    detail = await (await env.get(f"/api/media/{item.id}")).json()
    assert detail["can_publish"] is False
    res = await env.post(f"/api/media/{item.id}/publish")
    assert res.status == 400


async def test_diagnostics_use_honest_categories(env: Env) -> None:
    d = await (await env.get("/api/diagnostics")).json()
    allowed = {"operational", "degraded", "failed", "not_configured", "not_verified", "info"}
    assert {c["category"] for c in d["checks"]} <= allowed
    assert {p["category"] for p in d["platforms"]} <= allowed
    assert d["overall"] in allowed


async def test_timezone_setting_accepts_any_iana_zone_and_reaches_the_app(env: Env) -> None:
    """V2.3: the Mini App can set the device's zone (also ones outside the short list)."""
    settings = await (await env.get("/api/settings")).json()
    assert "America/New_York" in settings["options"]["timezone"]
    for zone in ("America/New_York", "America/Denver"):  # Denver isn't in the short list
        res = await env.client.patch("/api/settings", json={"timezone": zone}, headers=env.h())
        assert res.status == 200 and (await res.json())["values"]["timezone"] == zone
        boot = await (await env.get("/api/bootstrap")).json()
        assert boot["settings"]["timezone"] == zone
        assert env.ctx.app.settings.current.tz.key == zone  # the bot formats with it too
    for bad in ("UTC-5", "EST5EDT-ish", "Mars/Olympus"):
        res = await env.client.patch("/api/settings", json={"timezone": bad}, headers=env.h())
        assert res.status in (400, 422)
    assert env.ctx.app.settings.current.timezone == "America/Denver"


async def test_api_timestamps_stay_utc_whatever_the_display_zone(env: Env) -> None:
    await env.client.patch("/api/settings", json={"timezone": "America/New_York"}, headers=env.h())
    item = await env.make_media()
    await env.post(f"/api/media/{item.id}/action", {"action": "queue"})
    res = await env.client.put(
        f"/api/queue/{item.id}/schedule", json={"text": "tomorrow 21:38"}, headers=env.h()
    )
    body = await res.json()
    # Typed in New York time, returned as an unambiguous UTC instant for the client to format.
    stored = datetime.fromisoformat(body["scheduled_at"])
    assert stored.utcoffset() == timedelta(0)
    local = stored.astimezone(ZoneInfo("America/New_York"))
    assert (local.hour, local.minute) == (21, 38)
