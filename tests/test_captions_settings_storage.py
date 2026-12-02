"""Captions, settings persistence and storage safety."""

from __future__ import annotations

import os
import random
import time
from datetime import timedelta

import pytest

from app.database import MediaStatus
from app.services.captions import (
    CaptionContext,
    CaptionError,
    CaptionService,
    append_hashtags,
    normalize_hashtags,
    render_template,
)
from app.services.settings import AppSettings, SettingsService, next_choice
from app.services.storage import CleanupService, Storage, StorageError
from app.utils.timeutil import to_iso, utcnow
from tests.conftest import create_item

CTX = CaptionContext("bob", "tiktok", "https://www.tiktok.com/@bob/video/1", "so funny 😂")

# ---- caption templates -------------------------------------------------------------------


def test_render_known_variables():
    out = render_template("Credit: {creator} on {platform}\n{original_caption}\n{source_url}", CTX)
    assert out == "Credit: @bob on TikTok\nso funny 😂\nhttps://www.tiktok.com/@bob/video/1"


def test_render_is_not_str_format():
    tpl = "{creator.__class__} {0} {unknown} {{creator}} {creator!r}"
    out = render_template(tpl, CTX)
    assert "__class__" in out and "{unknown}" in out and "{0}" in out
    assert "{@bob}" in out  # only the exact {creator} token is substituted


def test_render_missing_creator():
    out = render_template("Credit: {creator}", CaptionContext(None, "instagram", None, None))
    assert out == "Credit: the original creator"


def test_hashtag_normalisation():
    assert normalize_hashtags("memes, #funny  reels #Funny") == "#memes #funny #reels"
    with pytest.raises(CaptionError):
        normalize_hashtags("#ok bad-tag")
    with pytest.raises(CaptionError):
        normalize_hashtags("   ")
    with pytest.raises(CaptionError):
        normalize_hashtags(" ".join(f"#t{i}" for i in range(31)))


def test_append_hashtags_dedupes():
    assert append_hashtags("Hello #memes", "#memes #reels") == "Hello #memes\n\n#reels"
    assert append_hashtags("", "#a #b") == "#a #b"
    assert append_hashtags("x #a", "#A") == "x #a"


# ---- caption presets ---------------------------------------------------------------------


async def test_preset_management_and_defaults(repos, settings, captions: CaptionService):
    await captions.seed_defaults()
    await captions.seed_defaults()  # idempotent
    presets = await repos.presets.list()
    assert [p.name for p in presets] == ["Credit"]
    assert settings.current.default_preset_id == presets[0].id
    assert settings.current.seeded

    p2 = await captions.create_preset("Hype", "🔥 {creator} 🔥")
    await captions.update_preset(p2.id, "🔥🔥 {creator}")
    assert (await repos.presets.get(p2.id)).template == "🔥🔥 {creator}"
    with pytest.raises(CaptionError):
        await captions.create_preset("", "x")
    with pytest.raises(CaptionError):
        await captions.create_preset("x", "   ")

    await captions.set_default_preset(p2.id)
    assert await captions.initial_caption(CTX) == "🔥🔥 @bob"
    await captions.delete_preset(p2.id)
    assert settings.current.default_preset_id is None
    assert await captions.initial_caption(CTX) == ""


async def test_caption_modes_and_default_hashtags(repos, settings):
    svc = CaptionService(repos.presets, repos.hashtags, repos.media, settings, rng=random.Random(1))
    a = await svc.create_preset("A", "A {creator}")
    await svc.create_preset("B", "B {creator}")
    g = await svc.create_group("Memes", "#memes #funny")
    await svc.set_default_preset(a.id)
    await svc.set_default_group(g.id)

    assert await svc.initial_caption(CTX) == "A @bob\n\n#memes #funny"
    await settings.update(caption_mode="none")
    assert await svc.initial_caption(CTX) == "#memes #funny"
    await settings.update(caption_mode="random")
    seen = {(await svc.initial_caption(CTX)).split()[0] for _ in range(30)}
    assert seen == {"A", "B"}
    await svc.delete_group(g.id)
    assert settings.current.default_hashtag_group_id is None


async def test_per_video_caption_overrides(repos, settings, captions):
    item = await create_item(repos, caption="")
    p = await captions.create_preset("Credit", "Credit: {creator}")
    g = await captions.create_group("G", "#one #two")
    item = await captions.apply_preset(item.id, p.id)
    assert item.caption == "Credit: @creator"
    item = await captions.add_hashtags(item.id, g.id)
    assert item.caption == "Credit: @creator\n\n#one #two"
    item = await captions.set_custom(item.id, "My words via {platform}")
    assert item.caption == "My words via TikTok"
    item = await captions.use_original(item.id)
    assert item.caption == "original text"
    item = await captions.clear(item.id)
    assert item.caption == ""
    with pytest.raises(CaptionError):
        await captions.set_custom(item.id, "x" * 2201)


# ---- settings ----------------------------------------------------------------------------


async def test_settings_persist_and_validate(repos):
    svc = SettingsService(repos.settings, AppSettings(timezone="UTC"))
    await svc.load()
    await svc.update(
        download_quality="720",
        retention_days=30,
        timezone="Asia/Karachi",
        duplicate_detection=False,
        max_concurrent_downloads=3,
    )
    reloaded = SettingsService(repos.settings, AppSettings())
    s = await reloaded.load()
    assert (s.download_quality, s.retention_days, s.timezone) == ("720", 30, "Asia/Karachi")
    assert s.duplicate_detection is False and s.max_concurrent_downloads == 3
    assert s.tz.key == "Asia/Karachi"
    for key, bad in [
        ("download_quality", "4k"),
        ("retention_days", 5),
        ("timezone", "Nope/Zone"),
        ("max_concurrent_downloads", 9),
        ("reminders_enabled", "yes"),
        ("default_preset_id", True),
        ("nonexistent", 1),
    ]:
        with pytest.raises(ValueError):
            await svc.update(**{key: bad})


async def test_corrupt_setting_falls_back_to_default(repos):
    await repos.settings.set_many({"download_quality": "8k", "timezone": "Europe/Paris"})
    s = await SettingsService(repos.settings, AppSettings()).load()
    assert s.download_quality == "original" and s.timezone == "Europe/Paris"


def test_next_choice_cycles():
    assert next_choice(("a", "b"), "a") == "b"
    assert next_choice(("a", "b"), "b") == "a"
    assert next_choice(("a", "b"), "zzz") == "a"


# ---- storage -----------------------------------------------------------------------------


def test_path_confinement(storage: Storage):
    ok = storage.resolve("media/originals/x.mp4")
    assert ok.is_relative_to(storage.root)
    for bad in (
        "../secret.txt",
        "media/../../etc/passwd",
        "/etc/passwd",
        "C:\\Windows\\win.ini",
        "",
    ):
        with pytest.raises(StorageError):
            storage.resolve(bad)
    with pytest.raises(StorageError):
        storage.rel(storage.root.parent / "outside.txt")


def test_temp_cleanup_spares_active_jobs(storage: Storage):
    active = storage.job_dir(1)
    (active / "media.mp4").write_bytes(b"x" * 10)
    stale = storage.job_dir(2)
    (stale / "media.mp4").write_bytes(b"x" * 20)
    (storage.temp / "orphan.txt").write_bytes(b"x")
    count, freed = storage.cleanup_temp({1})
    assert active.exists() and not stale.exists()
    assert count == 2 and freed == 21


def test_temp_cleanup_respects_min_age(storage: Storage):
    d = storage.job_dir(3)
    (d / "f").write_bytes(b"1")
    assert storage.cleanup_temp(set(), min_age_seconds=3600) == (0, 0)
    old = time.time() - 7200
    os.utime(d, (old, old))
    assert storage.cleanup_temp(set(), min_age_seconds=3600)[0] == 1


async def _item_with_files(repos, storage, source_id, status=None, saved=False, age_days=100):
    rel = f"media/originals/{source_id}.mp4"
    (storage.root / rel).write_bytes(b"v" * 100)
    item = await create_item(repos, source_id=source_id, original_path=rel, saved=int(saved))
    old = to_iso(utcnow() - timedelta(days=age_days))
    await repos.db.execute("UPDATE media_items SET created_at = ? WHERE id = ?", (old, item.id))
    if status == "QUEUED":
        await repos.media.transition(item.id, MediaStatus.QUEUED)
    elif status:
        if status == "MARKED_PUBLISHED":
            await repos.media.transition(item.id, MediaStatus.APPROVED)
        await repos.media.transition(item.id, MediaStatus(status))
    return await repos.media.require(item.id)


async def test_retention_cleanup_safeguards(repos, settings, storage):
    cleanup = CleanupService(storage, repos.media, repos.events, settings)
    queued = await _item_with_files(repos, storage, "queued", "QUEUED")
    pending = await _item_with_files(repos, storage, "pending")
    approved = await _item_with_files(repos, storage, "approved", "APPROVED")
    saved_pub = await _item_with_files(repos, storage, "savedpub", "MARKED_PUBLISHED", saved=True)
    young = await _item_with_files(repos, storage, "young", "REJECTED", age_days=1)
    old_pub = await _item_with_files(repos, storage, "oldpub", "MARKED_PUBLISHED")
    old_rej = await _item_with_files(repos, storage, "oldrej", "REJECTED")

    assert await cleanup.run_retention() == (0, 0)  # retention "Indefinitely" by default

    await settings.update(retention_days=30)
    items, size = await cleanup.retention_preview()
    assert {i.id for i in items} == {old_pub.id, old_rej.id}
    assert size == 200
    count, freed = await cleanup.run_retention()
    assert (count, freed) == (2, 200)
    for kept in (queued, pending, approved, saved_pub, young):
        again = await repos.media.require(kept.id)
        assert again.files_deleted == 0
        assert (storage.root / kept.original_path).exists()
    for gone in (old_pub, old_rej):
        again = await repos.media.require(gone.id)
        assert again.media_status == MediaStatus.DISCARDED and again.files_deleted == 1
        assert again.discarded_reason == "retention"
        assert not (storage.root / gone.original_path).exists()


async def test_retention_rechecks_saved_flag(repos, settings, storage):
    cleanup = CleanupService(storage, repos.media, repos.events, settings)
    await settings.update(retention_days=7)
    item = await _item_with_files(repos, storage, "racy", "REJECTED")
    items, _ = await cleanup.retention_preview()
    assert [i.id for i in items] == [item.id]
    await repos.media.set_saved(item.id, True)  # user saves it before cleanup runs
    assert not await repos.media.expire_for_retention(item.id, ["REJECTED"])
    assert (storage.root / item.original_path).exists()


async def test_discard_deletes_files_and_keeps_record(repos, settings, storage):
    cleanup = CleanupService(storage, repos.media, repos.events, settings)
    item = await _item_with_files(repos, storage, "d", "QUEUED", saved=True)
    result = await cleanup.discard(item.id)
    assert result.media_status == MediaStatus.DISCARDED
    assert result.files_deleted == 1 and result.original_path is None and result.saved == 0
    assert result.queue_position is None
    assert not (storage.root / item.original_path).exists()


async def test_delete_refuses_paths_outside_data_dir(repos, storage, tmp_path):
    victim = tmp_path / "victim.txt"
    victim.write_text("keep me")
    item = await create_item(repos, original_path="../victim.txt")
    storage.delete_item_files(item)
    assert victim.exists()


async def test_interrupted_discard_is_completed(repos, settings, storage):
    from app.database import MediaStatus
    from app.services.storage import CleanupService
    from tests.conftest import create_item

    keep = storage.originals / "keep.mp4"
    keep.write_bytes(b"k")
    gone = storage.originals / "gone.mp4"
    gone.write_bytes(b"g")
    kept = await create_item(repos, source_id="1", original_path=storage.rel(keep))
    item = await create_item(repos, source_id="2", original_path=storage.rel(gone))
    # Simulate a crash after the state change but before the files were deleted.
    await repos.media.transition(item.id, MediaStatus.DISCARDED)
    cleanup = CleanupService(storage, repos.media, repos.events, settings)
    assert await cleanup.finish_interrupted_discards() == 1
    assert not gone.exists() and keep.exists()
    fresh = await repos.media.require(item.id)
    assert fresh.files_deleted and fresh.original_path is None
    assert (await repos.media.require(kept.id)).media_status == MediaStatus.PENDING_REVIEW
    assert await cleanup.finish_interrupted_discards() == 0
