"""Instagram publishing: state machine, duplicate prevention, recovery, redaction.

Everything here runs against scripted fakes (tests/fake_instagram.py). Nothing is ever
published for real — live publication is never part of the automated suite.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from pathlib import Path

import pytest

from app.config import ConfigError, load_config
from app.database import Database, MediaStatus, Repositories
from app.database.models import PublicationStatus
from app.database.repositories import AccountBusy, OpenPublicationExists
from app.database.schema import MIGRATIONS, SCHEMA_VERSION
from app.publishers.instagram import GraphError, InstagramClient, classify
from app.services.media import MediaTools
from app.services.publishing import (
    AUTH_EXPIRED,
    CONNECTED,
    NOT_CONFIGURED,
    UNAVAILABLE,
    UNVERIFIED,
    VERIFIED,
    PublishError,
    PublishingService,
    caption_problems,
    reels_problems,
)
from app.services.settings import AppSettings, SettingsService
from app.services.storage import CleanupService
from app.utils.redact import redact
from app.utils.timeutil import utcnow
from tests.conftest import create_item
from tests.fake_instagram import IG_USER, TOKEN, FakePublisher, FakeTransport
from tests.mocked_bot import BOT_TOKEN

P = PublicationStatus


class Recorder:
    def __init__(self) -> None:
        self.updates: list[str] = []
        self.finished: list[str] = []

    async def publication_updated(self, pub) -> None:  # type: ignore[no-untyped-def]
        self.updates.append(pub.status)

    async def publication_finished(self, pub) -> None:  # type: ignore[no-untyped-def]
        self.finished.append(pub.status)


@pytest.fixture
def fake() -> FakePublisher:
    return FakePublisher()


@pytest.fixture
def recorder() -> Recorder:
    return Recorder()


def make_service(repos, storage, client, recorder=None, **kwargs) -> PublishingService:  # type: ignore[no-untyped-def]
    return PublishingService(
        repos=repos,
        storage=storage,
        media_tools=MediaTools(None, None),
        client=client,
        observer=recorder,
        redactor=lambda s: redact(s, [TOKEN]),
        poll_interval=0,
        poll_timeout=5,
        retry_delay=0,
        **kwargs,
    )


@pytest.fixture
def svc(repos, storage, fake, recorder) -> PublishingService:
    return make_service(repos, storage, fake, recorder)


async def ready_item(repos, storage, status=MediaStatus.APPROVED, **overrides):  # type: ignore[no-untyped-def]
    name = f"{overrides.pop('name', 'clip')}.mp4"
    path = storage.originals / name
    path.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 2048)
    values = {
        "original_path": storage.rel(path),
        "container": "mov",
        "video_codec": "h264",
        "audio_codec": "aac",
        "duration": 12.0,
        "width": 1080,
        "height": 1920,
        "file_size": path.stat().st_size,
        "caption": "Credit: @creator #reels",
    }
    values.update(overrides)
    item = await create_item(repos, **values)
    if status == MediaStatus.QUEUED:
        return await repos.media.transition(item.id, MediaStatus.QUEUED)
    if status != MediaStatus.PENDING_REVIEW:
        return await repos.media.transition(item.id, status)
    return item


async def run(svc: PublishingService, media_id: int, chat_id: int | None = 42):  # type: ignore[no-untyped-def]
    pub = await svc.start(media_id, chat_id)
    await svc.wait_idle()
    return await svc.repos.publications.require(pub.id)


# ---- happy path --------------------------------------------------------------------------


async def test_publish_success(svc, fake, repos, storage, recorder):
    item = await ready_item(repos, storage)
    pub = await run(svc, item.id)
    assert pub.pub_status == P.PUBLISHED
    assert pub.remote_media_id == "M1"
    assert pub.permalink == "https://www.instagram.com/reel/M1/"
    assert pub.published_at and pub.publish_requested_at and pub.container_id == "C1"
    assert pub.source_variant == "original"
    assert pub.caption == "Credit: @creator #reels"
    assert recorder.updates[0] == "PREPARING" and "UPLOADING" in recorder.updates
    assert "PROCESSING" in recorder.updates and "PUBLISHING" in recorder.updates
    assert recorder.finished == ["PUBLISHED"]
    assert fake.count("publish") == 1 and len(fake.posts) == 1
    uploaded = next(args for name, args in fake.calls if name == "upload")
    assert uploaded[1] == "clip.mp4"  # the stored original, not a Telegram preview
    fresh = await repos.media.require(item.id)
    assert fresh.media_status == MediaStatus.MARKED_PUBLISHED
    events = [e.kind for e in await repos.events.recent(10)]
    assert "ig_published" in events and "publish_started" in events


async def test_publish_from_queue_frees_queue_slot(svc, repos, storage):
    first = await ready_item(repos, storage, MediaStatus.QUEUED, name="a")
    second = await ready_item(repos, storage, MediaStatus.QUEUED, name="b", source_id="2")
    await run(svc, first.id)
    assert (await repos.media.require(first.id)).queue_position is None
    assert (await repos.media.require(second.id)).queue_position == 1


async def test_pending_review_cannot_be_published(svc, repos, storage, fake):
    item = await ready_item(repos, storage, MediaStatus.PENDING_REVIEW)
    with pytest.raises(PublishError):
        await svc.start(item.id, 42)
    assert fake.calls == []


async def test_not_configured(repos, storage):
    svc = make_service(repos, storage, None)
    item = await ready_item(repos, storage)
    with pytest.raises(PublishError) as exc:
        await svc.start(item.id, 42)
    assert exc.value.code == "NOT_CONFIGURED"
    assert (await svc.connection_status()).state == NOT_CONFIGURED


# ---- duplicate prevention ----------------------------------------------------------------


async def test_repeated_start_is_rejected_while_open(svc, repos, storage, fake):
    item = await ready_item(repos, storage)
    fake.processing = ["IN_PROGRESS"] * 3 + ["FINISHED"]
    await svc.start(item.id, 42)
    with pytest.raises(OpenPublicationExists):
        await svc.start(item.id, 42)
    await svc.wait_idle()
    assert len(fake.posts) == 1


async def test_concurrent_presses_create_one_publication(svc, repos, storage, fake):
    item = await ready_item(repos, storage)
    results = await asyncio.gather(
        *[svc.start(item.id, 42) for _ in range(5)], return_exceptions=True
    )
    started = [r for r in results if not isinstance(r, Exception)]
    assert len(started) == 1
    assert all(isinstance(r, OpenPublicationExists) for r in results if isinstance(r, Exception))
    await svc.wait_idle()
    assert len(fake.posts) == 1 and fake.count("create") == 1


async def test_already_published_video_is_never_republished(svc, repos, storage, fake):
    item = await ready_item(repos, storage)
    await run(svc, item.id)
    # Even if the owner moves it back to "approved", RepostKit refuses a second post.
    await repos.media.transition(item.id, MediaStatus.APPROVED)
    with pytest.raises(PublishError) as exc:
        await svc.start(item.id, 42)
    assert exc.value.code == "ALREADY_PUBLISHED"
    assert len(fake.posts) == 1


async def test_database_allows_one_open_publication(repos, storage):
    item = await ready_item(repos, storage)
    await repos.publications.create(item.id, caption="x")
    with pytest.raises(OpenPublicationExists):
        await repos.publications.create(item.id, caption="x")
    other = await ready_item(repos, storage, name="other", source_id="9")
    # V2.4: never two publications running on one account at the same time…
    with pytest.raises(AccountBusy):
        await repos.publications.create(other.id, caption="y")
    first = await repos.publications.open_for(item.id)
    await repos.publications.update(first.id, status="FAILED")
    await repos.publications.create(other.id, caption="y")  # …other videos unaffected after


# ---- ambiguous outcomes ------------------------------------------------------------------


async def test_publish_timeout_becomes_uncertain_and_is_not_retried(svc, repos, storage, fake):
    item = await ready_item(repos, storage)
    fake.publish_error = GraphError("no response from Meta (TimeoutError)", kind="network")
    pub = await run(svc, item.id)
    assert pub.pub_status == P.UNCERTAIN
    assert fake.count("publish") == 1  # never re-sent automatically
    assert fake.posts == []
    assert (await repos.media.require(item.id)).media_status == MediaStatus.APPROVED
    # A new publication is refused until the uncertain one is resolved.
    with pytest.raises(OpenPublicationExists):
        await svc.start(item.id, 42)

    fake.publish_error = None
    checked = await svc.reconcile(pub.id)  # read-only
    assert checked.pub_status == P.UNCERTAIN
    assert "NOT published" in (checked.error_message or "")
    assert fake.count("publish") == 1

    done = await svc.reconcile(pub.id, finish=True)  # explicit user action
    assert done.pub_status == P.PUBLISHED
    publishes = [args for name, args in fake.calls if name == "publish"]
    assert publishes == ["C1", "C1"]  # the same container, so at most one post
    assert len(fake.posts) == 1
    assert (await repos.media.require(item.id)).media_status == MediaStatus.MARKED_PUBLISHED


async def test_timeout_after_meta_published_is_reconciled(svc, repos, storage, fake):
    item = await ready_item(repos, storage)
    fake.publish_error = GraphError("no response", kind="network")
    fake.publish_succeeds_despite_error = True
    pub = await run(svc, item.id)
    assert pub.pub_status == P.PUBLISHED
    assert pub.remote_media_id == "M1" and pub.permalink  # found via caption match
    assert fake.count("publish") == 1 and len(fake.posts) == 1


async def test_server_error_on_publish_is_ambiguous(svc, repos, storage, fake):
    item = await ready_item(repos, storage)
    fake.publish_error = GraphError("Service unavailable", kind="transient", http_status=503)
    pub = await run(svc, item.id)
    assert pub.pub_status == P.UNCERTAIN
    assert fake.count("publish") == 1


async def test_reconcile_expired_container_fails_safely(svc, repos, storage, fake):
    item = await ready_item(repos, storage)
    fake.publish_error = GraphError("no response", kind="network")
    pub = await run(svc, item.id)
    fake.containers[pub.container_id] = "EXPIRED"
    done = await svc.reconcile(pub.id)
    assert done.pub_status == P.FAILED and done.error_code == "CONTAINER_EXPIRED"
    fake.publish_error = None
    again = await run(svc, item.id)  # a fresh, confirmed attempt is now allowed
    assert again.pub_status == P.PUBLISHED and len(fake.posts) == 1


# ---- definite failures -------------------------------------------------------------------


async def test_rejected_publish_fails_and_preserves_queue(svc, repos, storage, fake, recorder):
    item = await ready_item(repos, storage, MediaStatus.QUEUED)
    fake.publish_error = GraphError("Invalid parameter", kind="invalid", code=100, http_status=400)
    pub = await run(svc, item.id)
    assert pub.pub_status == P.FAILED
    assert pub.error_code == "100" and "rejected" in (pub.error_message or "")
    fresh = await repos.media.require(item.id)
    assert fresh.media_status == MediaStatus.QUEUED and fresh.queue_position == 1
    assert recorder.finished == ["FAILED"]

    fake.publish_error = None
    retried = await svc.retry(pub.id, 42)
    await svc.wait_idle()
    assert (await repos.publications.require(retried.id)).pub_status == P.PUBLISHED


async def test_upload_failure_before_publish(svc, repos, storage, fake):
    item = await ready_item(repos, storage)
    fake.upload_error = GraphError("no response", kind="network")
    pub = await run(svc, item.id)
    assert pub.pub_status == P.FAILED
    assert "Nothing was published" in (pub.error_message or "")
    assert fake.count("publish") == 0


async def test_processing_error(svc, repos, storage, fake):
    item = await ready_item(repos, storage)
    fake.processing = ["IN_PROGRESS", "ERROR"]
    pub = await run(svc, item.id)
    assert pub.pub_status == P.FAILED and fake.count("publish") == 0


async def test_processing_timeout(repos, storage, fake):
    svc = make_service(repos, storage, fake)
    svc.poll_timeout = 0.05
    fake.processing = ["IN_PROGRESS"] * 10_000
    item = await ready_item(repos, storage)
    pub = await run(svc, item.id)
    assert pub.pub_status == P.FAILED and pub.error_code == "PROCESSING_TIMEOUT"
    assert fake.count("publish") == 0


async def test_quota_reached(svc, repos, storage, fake):
    from app.publishers.instagram import PublishingLimit

    fake.limit = PublishingLimit(usage=50, total=50)
    item = await ready_item(repos, storage)
    pub = await run(svc, item.id)
    assert pub.pub_status == P.FAILED and pub.error_code == "RATE"
    assert fake.count("create") == 0


async def test_incompatible_video_is_refused_locally(svc, repos, storage, fake):
    item = await ready_item(repos, storage, video_codec="vp9", container="matroska")
    with pytest.raises(PublishError) as exc:
        await svc.start(item.id, 42)
    assert "Reels-compatible" in exc.value.message
    assert fake.calls == []


async def test_preview_used_when_original_incompatible(svc, repos, storage):
    preview = storage.previews / "p.preview.mp4"
    preview.write_bytes(b"\x00" * 100)
    item = await ready_item(
        repos,
        storage,
        video_codec="vp9",
        container="matroska",
        preview_path=storage.rel(preview),
        preview_size=100,
    )
    plan = svc.plan(item)
    assert plan.ok and plan.variant == "preview"
    assert any("preview will be published" in w for w in plan.warnings)


def test_reels_rules():
    ok = {
        "container": "mov",
        "video_codec": "h264",
        "audio_codec": "aac",
        "duration": 30,
        "size": 10_000,
        "width": 1080,
    }
    assert reels_problems(**ok) == []
    assert reels_problems(**{**ok, "video_codec": "hevc"}) == []
    assert reels_problems(**{**ok, "audio_codec": None}) == []  # silent GIF-style videos
    assert reels_problems(**{**ok, "duration": 2}) and reels_problems(**{**ok, "duration": 901})
    assert reels_problems(**{**ok, "size": 301 * 1024 * 1024})
    assert reels_problems(**{**ok, "width": 3840})
    assert reels_problems(**{**ok, "audio_codec": "opus"})
    assert caption_problems("#a " * 31)
    assert caption_problems("x" * 2201)
    assert caption_problems("#a " * 30) == []


# ---- connection status & authentication --------------------------------------------------


async def test_connection_states(repos, storage, fake):
    svc = make_service(repos, storage, fake)
    assert (await svc.connection_status()).state == UNVERIFIED
    status = await svc.check_connection()
    assert status.state == CONNECTED and status.account_name == "@my_creator"
    assert "API posts" in status.detail
    item = await ready_item(repos, storage)
    await run(svc, item.id)
    assert (await svc.connection_status()).state == VERIFIED

    fake.account_error = GraphError("timeout", kind="network")
    assert (await svc.check_connection()).state == UNAVAILABLE


async def test_authentication_expired(repos, storage, fake):
    svc = make_service(repos, storage, fake)
    fake.account_error = GraphError(
        "Error validating access token: Session has expired", kind="auth", code=190
    )
    status = await svc.check_connection()
    assert status.state == AUTH_EXPIRED
    item = await ready_item(repos, storage)
    with pytest.raises(PublishError) as exc:
        await svc.start(item.id, 42)
    assert exc.value.code == "AUTH_EXPIRED"
    assert fake.count("create") == 0


async def test_auth_error_during_publish_marks_connection_expired(svc, repos, storage, fake):
    item = await ready_item(repos, storage)
    fake.create_error = GraphError("Session has expired", kind="auth", code=190)
    pub = await run(svc, item.id)
    assert pub.pub_status == P.FAILED and pub.error_code == "190"
    assert (await svc.connection_status()).state == AUTH_EXPIRED


async def test_token_expiry_warnings(repos, storage, fake):
    # The service counts days from the UTC date; using the machine's local date here made
    # the test fail every evening in time zones west of UTC.
    today = utcnow().date()
    soon = make_service(repos, storage, fake, token_expires_at=today + timedelta(days=3))
    status = await soon.connection_status()
    assert status.state == UNVERIFIED and any("expires in 3" in w for w in status.warnings)
    past = make_service(repos, storage, fake, token_expires_at=today - timedelta(days=1))
    assert (await past.connection_status()).state == AUTH_EXPIRED


async def test_instagram_login_is_reported_unverified(repos, storage, fake):
    fake.login_type = "instagram"
    status = await make_service(repos, storage, fake).connection_status()
    assert any("Facebook Login" in w for w in status.warnings)


async def test_credentials_changed_resets_status(repos, storage, fake):
    svc = make_service(repos, storage, fake)
    await svc.check_connection()
    fake.user_id = "17841499999999999"
    assert (await svc.connection_status()).state == UNVERIFIED


# ---- restart recovery --------------------------------------------------------------------


async def test_resume_after_restart(repos, storage, fake, recorder):
    svc = make_service(repos, storage, fake, recorder)
    a = await ready_item(repos, storage, name="a", source_id="1")
    b = await ready_item(repos, storage, name="b", source_id="2")
    c = await ready_item(repos, storage, name="c", source_id="3")

    # V2.3 databases could hold several running publications at once (V2.4 forbids
    # starting them concurrently), so create each one parked and set the states afterwards.
    uploading = await repos.publications.create(a.id, caption="a")
    await repos.publications.update(uploading.id, status=P.FAILED)

    cid_b, _ = await fake.create_reels_container("b")
    fake.containers[cid_b] = "FINISHED"
    fake._post(cid_b)  # Meta posted it, but the bot died before recording the answer
    in_flight = await repos.publications.create(b.id, caption="b")
    await repos.publications.update(in_flight.id, status=P.FAILED)

    cid_c, _ = await fake.create_reels_container("c")
    fake.containers[cid_c] = "FINISHED"
    fake._progress[cid_c].clear()
    not_sent = await repos.publications.create(c.id, caption="c")
    await repos.publications.update(not_sent.id, status=P.PUBLISHING, container_id=cid_c)
    await repos.publications.update(uploading.id, status=P.UPLOADING, container_id="C9")
    await repos.publications.update(
        in_flight.id, status=P.PUBLISHING, container_id=cid_b, publish_requested_at="2026-01-01"
    )

    publishes_before = fake.count("publish")
    assert await svc.resume_interrupted() == 3
    assert fake.count("publish") == publishes_before  # recovery never publishes

    assert (await repos.publications.require(uploading.id)).error_code == "INTERRUPTED"
    assert (await repos.publications.require(uploading.id)).pub_status == P.FAILED
    assert (await repos.publications.require(in_flight.id)).pub_status == P.PUBLISHED
    assert (await repos.media.require(b.id)).media_status == MediaStatus.MARKED_PUBLISHED
    pending = await repos.publications.require(not_sent.id)
    assert pending.pub_status == P.UNCERTAIN and "NOT published" in pending.error_message
    assert (await repos.media.require(c.id)).media_status == MediaStatus.APPROVED


async def test_publication_state_survives_reopen(tmp_path, storage):
    db = await Database.open(tmp_path / "p.db")
    repos = Repositories(db)
    item = await ready_item(repos, storage)
    pub = await repos.publications.create(item.id, caption="hello", account_name="@me")
    await repos.publications.update(pub.id, status=P.UNCERTAIN, container_id="C5")
    await db.close()
    db2 = await Database.open(tmp_path / "p.db")
    again = await Repositories(db2).publications.require(pub.id)
    assert again.pub_status == P.UNCERTAIN and again.container_id == "C5"
    assert again.account_name == "@me"
    await db2.close()


# ---- media protection --------------------------------------------------------------------


async def test_discard_blocked_while_publishing(repos, storage):
    settings = SettingsService(repos.settings, AppSettings())
    cleanup = CleanupService(storage, repos.media, repos.events, settings, repos.publications)
    item = await ready_item(repos, storage)
    await repos.publications.create(item.id, caption="x")
    with pytest.raises(ValueError):
        await cleanup.discard(item.id)
    assert Path(storage.resolve(item.original_path)).is_file()


# ---- database migration ------------------------------------------------------------------


async def test_v1_database_migrates_without_data_loss(tmp_path):
    import aiosqlite

    path = tmp_path / "v1.db"
    conn = await aiosqlite.connect(str(path))
    await conn.executescript(f"BEGIN;\n{MIGRATIONS[0]}\nPRAGMA user_version = 1;\nCOMMIT;")
    await conn.execute(
        "INSERT INTO media_items (platform, original_url, canonical_url, caption, status, "
        "created_at, updated_at) VALUES ('tiktok','u','c','keep me','APPROVED','t','t')"
    )
    await conn.execute("INSERT INTO settings (key, value) VALUES ('retention_days', '30')")
    await conn.commit()
    await conn.close()

    db = await Database.open(path)
    assert await db.scalar("PRAGMA user_version") == SCHEMA_VERSION == 4
    repos = Repositories(db)
    item = await repos.media.require(1)
    assert item.caption == "keep me" and item.media_count is None and item.community is None
    assert (await repos.settings.all())["retention_days"] == 30  # preference untouched
    assert await repos.publications.count_by_status(["PUBLISHED"]) == 0
    assert await repos.messages.counts() == {}
    await db.close()


async def test_v2_database_upgrades_to_v22_keeping_media_settings_and_queue(tmp_path):
    """V2.2 only adds a nullable column: existing videos, IDs, queue and settings survive."""
    import aiosqlite

    path = tmp_path / "v2.db"
    conn = await aiosqlite.connect(str(path))
    await conn.executescript(
        f"BEGIN;\n{MIGRATIONS[0]}\n{MIGRATIONS[1]}\nPRAGMA user_version = 2;\nCOMMIT;"
    )
    for i, (platform, status, pos) in enumerate(
        [("tiktok", "QUEUED", 1), ("instagram", "APPROVED", None), ("x", "QUEUED", 2)], start=1
    ):
        await conn.execute(
            "INSERT INTO media_items (id, platform, source_id, original_url, canonical_url, "
            "caption, status, queue_position, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,'t','t')",
            (i * 10, platform, f"s{i}", f"u{i}", f"c{i}", f"cap {i}", status, pos),
        )
    await conn.execute("INSERT INTO settings (key, value) VALUES ('interface_mode', '\"miniapp\"')")
    await conn.commit()
    await conn.close()

    db = await Database.open(path)
    try:
        assert await db.scalar("PRAGMA user_version") == SCHEMA_VERSION
        repos = Repositories(db)
        items = [await repos.media.require(i) for i in (10, 20, 30)]  # IDs unchanged
        assert [i.platform for i in items] == ["tiktok", "instagram", "x"]
        assert [i.queue_position for i in items] == [1, None, 2]
        assert all(i.community is None for i in items)
        assert (await repos.settings.all())["interface_mode"] == "miniapp"
    finally:
        await db.close()


# ---- API client & credential safety ------------------------------------------------------


async def test_client_requests_use_header_auth_only():
    transport = FakeTransport(
        [
            (200, {"id": "C1", "uri": "https://rupload.facebook.com/ig-api-upload/v27.0/C1"}),
            (200, {"success": True, "message": "Upload successful."}),
            (200, {"status_code": "FINISHED"}),
            (200, {"id": "M1"}),
        ]
    )
    client = InstagramClient(access_token=TOKEN, user_id=IG_USER, transport=transport)
    cid, uri = await client.create_reels_container("cap", share_to_feed=False)
    assert (cid, uri) == ("C1", "https://rupload.facebook.com/ig-api-upload/v27.0/C1")
    video = Path(__file__)
    await client.upload(uri, video)
    assert (await client.container_status(cid)).status_code == "FINISHED"
    assert await client.publish(cid) == "M1"

    create, upload, _status, publish = transport.requests
    assert create["url"] == f"https://graph.facebook.com/v27.0/{IG_USER}/media"
    assert create["data"] == {
        "media_type": "REELS",
        "upload_type": "resumable",
        "caption": "cap",
        "share_to_feed": "false",
    }
    assert upload["headers"]["Authorization"] == f"OAuth {TOKEN}"
    assert upload["headers"]["offset"] == "0"
    assert upload["headers"]["file_size"] == str(video.stat().st_size)
    assert publish["data"] == {"creation_id": "C1"}
    for req in transport.requests:
        assert TOKEN not in req["url"]
        assert TOKEN not in str(req["params"]) and TOKEN not in str(req["data"])
    assert create["headers"]["Authorization"] == f"Bearer {TOKEN}"


async def test_instagram_login_uses_instagram_host():
    transport = FakeTransport([(200, {"id": IG_USER, "username": "me"})])
    client = InstagramClient(
        access_token=TOKEN, user_id=IG_USER, login_type="instagram", transport=transport
    )
    account = await client.account()
    assert account.username == "me"
    assert transport.requests[0]["url"].startswith("https://graph.instagram.com/v27.0/")
    assert not client.documented_local_upload


async def test_client_refuses_foreign_upload_host():
    client = InstagramClient(access_token=TOKEN, user_id=IG_USER, transport=FakeTransport([]))
    with pytest.raises(GraphError):
        await client.upload("https://evil.example/upload", Path(__file__))


async def test_unexpected_upload_uri_is_replaced_with_documented_one():
    transport = FakeTransport([(200, {"id": "C7", "uri": "https://evil.example/x"})])
    client = InstagramClient(access_token=TOKEN, user_id=IG_USER, transport=transport)
    _cid, uri = await client.create_reels_container("c")
    assert uri == "https://rupload.facebook.com/ig-api-upload/v27.0/C7"


@pytest.mark.parametrize(
    ("status", "body", "kind", "ambiguous"),
    [
        (400, {"error": {"code": 190, "message": "Session has expired"}}, "auth", False),
        (400, {"error": {"code": 4, "message": "Application request limit"}}, "rate", False),
        (
            400,
            {"error": {"code": 9, "error_subcode": 2207042, "message": "max posts"}},
            "rate",
            False,
        ),
        (403, {"error": {"code": 10, "message": "Permission denied"}}, "permission", False),
        (400, {"error": {"code": 100, "message": "Invalid parameter"}}, "invalid", False),
        (
            500,
            {"error": {"code": 2, "message": "Service temporarily unavailable"}},
            "transient",
            True,
        ),
        (502, {}, "transient", True),
    ],
)
def test_error_classification(status, body, kind, ambiguous):
    err = classify(status, body)
    assert err.kind == kind and err.ambiguous == ambiguous


async def test_network_error_never_leaks_url_or_token():
    class Boom:
        async def request(self, *a, **k):  # type: ignore[no-untyped-def]
            from app.publishers.instagram import AiohttpTransport

            return await AiohttpTransport().request(
                "GET", f"http://127.0.0.1:9/?access_token={TOKEN}", timeout=2
            )

    client = InstagramClient(access_token=TOKEN, user_id=IG_USER, transport=Boom())
    with pytest.raises(GraphError) as exc:
        await client.account()
    assert exc.value.kind == "network"
    assert TOKEN not in str(exc.value) and "127.0.0.1" not in str(exc.value)


def test_meta_tokens_are_redacted():
    text = (
        f"token={TOKEN} Authorization: OAuth {TOKEN} "
        "IGQWRPa1ZAabcdefghijklmnopqrstuvwxyz0123 EAAB" + "x" * 40
    )
    out = redact(text)
    assert TOKEN not in out and "IGQWRPa1ZA" not in out and "EAABxxxx" not in out


async def test_failure_details_are_redacted(svc, repos, storage, fake):
    item = await ready_item(repos, storage)
    fake.publish_error = GraphError(f"bad token {TOKEN}", kind="invalid", code=100)
    pub = await run(svc, item.id)
    assert pub.pub_status == P.FAILED
    assert TOKEN not in (pub.error_detail or "") and TOKEN not in (pub.error_message or "")


def _config(**extra):  # type: ignore[no-untyped-def]
    return load_config(
        _env_file=None, telegram_bot_token=BOT_TOKEN, telegram_owner_id="42", **extra
    )


def test_instagram_config_is_optional():
    config = _config()
    assert not config.instagram_configured and not config.instagram_partially_configured
    assert config.secret_values == [BOT_TOKEN]


def test_instagram_config_validation():
    config = _config(instagram_access_token=TOKEN, instagram_user_id=IG_USER)
    assert config.instagram_configured and TOKEN in config.secret_values
    assert config.instagram_login_type == "facebook"
    assert _config(instagram_access_token=TOKEN).instagram_partially_configured
    with pytest.raises(ConfigError, match="INSTAGRAM_USER_ID"):
        _config(instagram_access_token=TOKEN, instagram_user_id="@my_creator")
    with pytest.raises(ConfigError, match="INSTAGRAM_ACCESS_TOKEN"):
        _config(instagram_access_token="short", instagram_user_id=IG_USER)
    with pytest.raises(ConfigError, match="INSTAGRAM_LOGIN_TYPE"):
        _config(instagram_access_token=TOKEN, instagram_user_id=IG_USER, instagram_login_type="x")
    with pytest.raises(ConfigError, match="INSTAGRAM_API_VERSION"):
        _config(instagram_api_version="latest")
    try:
        _config(instagram_access_token=TOKEN, instagram_user_id="@bad")
    except ConfigError as exc:
        assert TOKEN not in str(exc)


async def test_diagnostics_never_contain_the_token(tmp_path, caplog):
    from app.main import build_context, config_summary
    from app.services.storage import Storage

    config = _config(
        instagram_access_token=TOKEN, instagram_user_id=IG_USER, data_dir=tmp_path / "data"
    )
    storage = Storage(config.data_dir)
    storage.ensure_dirs()
    caplog.set_level(logging.DEBUG)
    app = await build_context(config, storage)
    app.publishing.client = FakePublisher()
    app.publishing.client.account_error = GraphError(f"bad {TOKEN}", kind="auth", code=190)
    await app.publishing.check_connection()
    report = await app.diagnostics.build_report()
    health = await app.diagnostics.health()
    assert TOKEN not in report
    assert TOKEN not in str(config_summary(config, app.media_tools))
    assert TOKEN not in str([c.detail for c in health.checks])
    assert "Instagram publishing" in [c.name for c in health.checks]
    assert TOKEN not in caplog.text
    await app.repos.db.close()
