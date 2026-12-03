"""V2.2 native Telegram delivery ("Save Video") from the Mini App.

The real aiohttp application and the real ``Presenter`` run against a recording Telegram
session double (``mocked_bot``): nothing is sent to Telegram. These tests prove the
delivery *logic* (authorisation, destination, media choice, de-duplication, failures);
whether Telegram clients then offer "Save to Photos" is a client feature, documented in
docs/MINI_APP.md, and is not something an automated test can verify.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.bot.presenter import (
    DELIVERY_ORIGINAL,
    DELIVERY_PREVIEW,
    DELIVERY_TOO_LARGE,
    Presenter,
    VideoDelivery,
)
from app.web import api as web_api
from app.web.delivery import DeliveryManager, DeliveryRateLimited
from tests.mocked_bot import make_bot
from tests.test_web import OWNER, STRANGER, Env, init_data
from tests.test_web import env as env  # pytest fixture re-export


@pytest.fixture
def tg(env: Env) -> Any:
    """Attach a real Presenter backed by a recording Telegram session."""
    bot, session = make_bot()
    env.ctx.app.presenter = Presenter(bot, env.ctx.app)
    return session


def sent_videos(session: Any) -> list[Any]:
    return session.calls("SendVideo")


async def send(env: Env, media_id: int, **body: Any) -> Any:
    return await env.post(f"/api/media/{media_id}/send", {"what": "video", **body})


# ---- authorisation & destination ---------------------------------------------------------


async def test_delivery_requires_a_session(env: Env, tg: Any) -> None:
    item = await env.make_media()
    res = await env.client.post(f"/api/media/{item.id}/send", json={"what": "video"})
    assert res.status == 401
    assert sent_videos(tg) == []


async def test_strangers_cannot_get_a_session(env: Env, tg: Any) -> None:
    res = await env.client.post("/api/auth/session", json={"init_data": init_data(STRANGER)})
    assert res.status == 403


async def test_client_cannot_choose_the_destination_chat(env: Env, tg: Any) -> None:
    item = await env.make_media()
    res = await send(env, item.id, chat_id=STRANGER)
    assert res.status == 422  # unknown fields are rejected outright
    assert sent_videos(tg) == []


async def test_video_is_delivered_natively_to_the_owner(env: Env, tg: Any) -> None:
    item = await env.make_media()
    res = await send(env, item.id)
    assert res.status == 200, await res.text()
    data = await res.json()
    assert data["status"] == "sent"
    assert data["outcome"] == DELIVERY_ORIGINAL
    assert data["as_video"] is True
    calls = sent_videos(tg)
    assert len(calls) == 1
    assert calls[0].chat_id == OWNER  # always the verified owner's private chat
    assert calls[0].supports_streaming is True
    assert "Original" in calls[0].caption
    assert tg.calls("SendDocument") == []  # a playable video is never sent as a file


async def test_delivery_never_exposes_paths(env: Env, tg: Any) -> None:
    item = await env.make_media()
    text = await (await send(env, item.id)).text()
    assert "originals" not in text and str(env.ctx.app.storage.root) not in text


@pytest.mark.parametrize("bad", ["0", "abc", "-1", "99999999999999999999"])
async def test_invalid_media_ids_are_rejected(env: Env, tg: Any, bad: str) -> None:
    res = await env.post(f"/api/media/{bad}/send", {"what": "video"})
    assert res.status in (404, 422)
    assert sent_videos(tg) == []


async def test_unknown_media_is_404(env: Env, tg: Any) -> None:
    res = await send(env, 4321)
    assert res.status == 404


# ---- media availability -----------------------------------------------------------------


async def test_missing_file_is_reported_without_sending(env: Env, tg: Any) -> None:
    item = await env.make_media()
    env.ctx.app.storage.resolve(item.original_path).unlink()
    res = await send(env, item.id)
    assert res.status == 404
    assert (await res.json())["error"]["code"] == "missing_file"
    assert sent_videos(tg) == [] and tg.calls("SendMessage") == []


async def test_discarded_video_is_gone(env: Env, tg: Any) -> None:
    item = await env.make_media()
    await env.post(f"/api/media/{item.id}/action", {"action": "reject"})
    await env.post(f"/api/media/{item.id}/action", {"action": "discard"})
    res = await send(env, item.id)
    assert res.status == 410
    assert sent_videos(tg) == []


async def test_non_playable_original_is_sent_as_a_file_and_said_so(env: Env, tg: Any) -> None:
    item = await env.make_media(preview_note="This format can't play in Telegram.")
    data = await (await send(env, item.id)).json()
    assert data["status"] == "sent" and data["as_video"] is False
    assert "file" in data["message"]
    assert len(tg.calls("SendDocument")) == 1


async def test_oversized_original_sends_a_labelled_preview(env: Env, tg: Any) -> None:
    app = env.ctx.app
    preview = app.storage.previews / "p.preview.mp4"
    preview.write_bytes(b"\x00" * 1000)
    item = await env.make_media(preview_path=app.storage.rel(preview), preview_size=1000)
    object.__setattr__(app.config, "telegram_upload_limit_mb", 0)  # everything is "too big"
    data = await (await send(env, item.id)).json()
    assert data["status"] == "sent" and data["outcome"] == DELIVERY_PREVIEW
    assert "Preview" in data["message"] and "too large" in data["message"]
    caption = sent_videos(tg)[0].caption
    assert caption.startswith("📥 <b>Preview</b>")  # never presented as the original


async def test_oversized_without_preview_fails_honestly(env: Env, tg: Any) -> None:
    app = env.ctx.app
    item = await env.make_media()
    object.__setattr__(app.config, "telegram_upload_limit_mb", 0)
    data = await (await send(env, item.id)).json()
    assert data["status"] == "failed" and data["outcome"] == DELIVERY_TOO_LARGE
    assert "upload limit" in data["message"]
    assert sent_videos(tg) == []
    assert tg.calls("SendMessage") == []  # the Mini App explains it; the chat stays clean


# ---- duplicates, retries, background delivery --------------------------------------------


async def test_repeated_taps_deliver_once(env: Env, tg: Any) -> None:
    item = await env.make_media()
    first = await (await send(env, item.id)).json()
    second = await (await send(env, item.id)).json()
    assert first["status"] == second["status"] == "sent"
    assert second["repeat"] is True
    assert len(sent_videos(tg)) == 1


async def test_explicit_send_again_delivers_again(env: Env, tg: Any) -> None:
    item = await env.make_media()
    await send(env, item.id)
    data = await (await send(env, item.id, again=True)).json()
    assert data["status"] == "sent" and data["repeat"] is False
    assert len(sent_videos(tg)) == 2


async def test_file_id_is_reused_on_the_next_delivery(env: Env, tg: Any) -> None:
    item = await env.make_media()
    await send(env, item.id)
    await send(env, item.id, again=True)
    calls = sent_videos(tg)
    assert isinstance(calls[1].video, str) and calls[1].video.startswith("VIDEO")


async def test_slow_delivery_answers_202_and_can_be_polled(
    env: Env, tg: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    item = await env.make_media()
    release = asyncio.Event()
    presenter = env.ctx.app.presenter
    real = presenter.deliver_video

    async def slow(*args: Any, **kwargs: Any) -> VideoDelivery:
        await release.wait()
        return await real(*args, **kwargs)

    monkeypatch.setattr(presenter, "deliver_video", slow)
    monkeypatch.setattr(web_api, "DELIVERY_WAIT_SECONDS", 0.05)
    res = await send(env, item.id)
    assert res.status == 202
    assert (await res.json())["status"] == "sending"
    # A second tap while uploading joins the running delivery.
    again = await send(env, item.id)
    assert again.status == 202 and (await again.json())["repeat"] is True
    poll = await (await env.get(f"/api/media/{item.id}/send")).json()
    assert poll["status"] == "sending"
    release.set()
    for _ in range(50):
        poll = await (await env.get(f"/api/media/{item.id}/send")).json()
        if poll["status"] != "sending":
            break
        await asyncio.sleep(0.02)
    assert poll["status"] == "sent"
    assert len(sent_videos(tg)) == 1


async def test_idle_status_before_any_delivery(env: Env, tg: Any) -> None:
    item = await env.make_media()
    data = await (await env.get(f"/api/media/{item.id}/send")).json()
    assert data == {"media_id": item.id, "status": "idle"}


async def test_telegram_failure_is_reported_and_retry_works(
    env: Env, tg: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    item = await env.make_media()
    presenter = env.ctx.app.presenter
    real = presenter.deliver_video
    calls = {"n": 0}

    async def flaky(*args: Any, **kwargs: Any) -> VideoDelivery:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("Telegram is down")
        return await real(*args, **kwargs)

    monkeypatch.setattr(presenter, "deliver_video", flaky)
    failed = await (await send(env, item.id)).json()
    assert failed["status"] == "failed" and "Try again" in failed["message"]
    assert "Telegram is down" not in failed["message"]  # internals are not leaked
    retried = await (await send(env, item.id)).json()
    assert retried["status"] == "sent"


async def test_delivery_without_bot_is_never_a_fake_success(env: Env) -> None:
    item = await env.make_media()
    res = await send(env, item.id)
    assert res.status == 503


async def test_manager_rate_limits_per_owner() -> None:
    mgr = DeliveryManager(max_per_minute=2, cooldown=0)

    async def ok() -> VideoDelivery:
        return VideoDelivery(DELIVERY_ORIGINAL, "Original sent", as_video=True)

    for media_id in (1, 2):
        await mgr.wait(mgr.start(1, media_id, ok), 1)
    with pytest.raises(DeliveryRateLimited):
        mgr.start(1, 3, ok)
    # Another owner has their own budget.
    await mgr.wait(mgr.start(2, 3, ok), 1)
    await mgr.shutdown()


async def test_api_rate_limit_returns_429(env: Env, tg: Any) -> None:
    env.ctx.deliveries = DeliveryManager(max_per_minute=1)
    a = await env.make_media()
    b = await env.make_media()
    assert (await send(env, a.id)).status == 200
    assert (await send(env, b.id)).status == 429


# ---- preference & classic compatibility --------------------------------------------------


async def test_save_method_preference_is_persistent(env: Env) -> None:
    boot = await (await env.get("/api/bootstrap")).json()
    assert boot["settings"]["video_save_method"] == "telegram"  # the new default
    res = await env.client.patch(
        "/api/settings", json={"video_save_method": "file"}, headers=env.h()
    )
    assert res.status == 200
    values = (await res.json())["values"]
    assert values["video_save_method"] == "file"
    await env.ctx.app.settings.load()  # re-read from SQLite
    assert env.ctx.app.settings.current.video_save_method == "file"
    bad = await env.client.patch(
        "/api/settings", json={"video_save_method": "photos"}, headers=env.h()
    )
    assert bad.status == 422


async def test_classic_get_original_is_unchanged(env: Env, tg: Any) -> None:
    item = await env.make_media()
    status = await env.ctx.app.presenter.send_original(OWNER, item)
    assert status == "Original sent"
    assert len(sent_videos(tg)) == 1


async def test_classic_still_explains_missing_files_in_chat(env: Env, tg: Any) -> None:
    item = await env.make_media()
    env.ctx.app.storage.resolve(item.original_path).unlink()
    status = await env.ctx.app.presenter.send_original(OWNER, item)
    assert status == "Original file missing"
    assert len(tg.calls("SendMessage")) == 1
