"""Deterministic caption handling: presets, hashtag groups and safe template rendering.

Templates support a fixed set of variables only — ``{creator}``, ``{platform}``,
``{source_url}``, ``{original_caption}`` — substituted with a regular expression (never
``str.format``), so user text can't reach attributes or format specs.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass

from app.database.models import CaptionPreset, HashtagGroup, MediaItem
from app.database.repositories import HashtagRepository, MediaRepository, PresetRepository
from app.downloaders import creator_handle, platform_name
from app.services.settings import SettingsService

VARIABLES = ("creator", "platform", "source_url", "original_caption", "community")
_VAR_RE = re.compile(r"\{(" + "|".join(VARIABLES) + r")\}")
_TAG_RE = re.compile(r"^#?([0-9A-Za-z_À-￿]{1,100})$")
MAX_CAPTION = 2200  # Instagram caption limit
MAX_TEMPLATE = 2000
MAX_NAME = 40
MAX_TAGS = 30  # Instagram allows at most 30 hashtags per post


class CaptionError(ValueError):
    pass


@dataclass
class CaptionContext:
    creator: str | None
    platform: str | None
    source_url: str | None
    original_caption: str | None
    community: str | None = None  # V2.2: e.g. "r/videos"

    @classmethod
    def from_item(cls, item: MediaItem) -> CaptionContext:
        return cls(
            item.creator,
            item.platform,
            item.canonical_url,
            item.original_caption,
            item.community,
        )

    def values(self) -> dict[str, str]:
        return {
            "creator": creator_handle(self.platform, self.creator) or "the original creator",
            "community": self.community or "",
            "platform": platform_name(self.platform) if self.platform else "",
            "source_url": self.source_url or "",
            "original_caption": self.original_caption or "",
        }


def render_template(template: str, ctx: CaptionContext) -> str:
    values = ctx.values()
    rendered = _VAR_RE.sub(lambda m: values[m.group(1)], template)
    return re.sub(r"\n{3,}", "\n\n", rendered).strip()


def normalize_hashtags(text: str) -> str:
    """'memes, #funny  reels' → '#memes #funny #reels' (deduplicated, validated)."""
    tags: list[str] = []
    seen: set[str] = set()
    for raw in re.split(r"[\s,;]+", text.strip()):
        if not raw:
            continue
        m = _TAG_RE.match(raw)
        if not m:
            raise CaptionError(f"{raw!r} is not a valid hashtag")
        tag = "#" + m.group(1)
        if tag.lower() not in seen:
            seen.add(tag.lower())
            tags.append(tag)
    if not tags:
        raise CaptionError("no hashtags found")
    if len(tags) > MAX_TAGS:
        raise CaptionError(f"at most {MAX_TAGS} hashtags per group")
    return " ".join(tags)


def append_hashtags(caption: str, tags: str) -> str:
    existing = {t.lower() for t in re.findall(r"#[^\s#]+", caption)}
    new = [t for t in tags.split() if t.lower() not in existing]
    if not new:
        return caption
    joined = " ".join(new)
    return f"{caption.rstrip()}\n\n{joined}" if caption.strip() else joined


def check_caption(caption: str) -> str:
    caption = caption.strip()
    if len(caption) > MAX_CAPTION:
        raise CaptionError(f"captions can be at most {MAX_CAPTION} characters (Instagram limit)")
    return caption


def check_name(name: str) -> str:
    name = " ".join(name.split())
    if not name:
        raise CaptionError("name can't be empty")
    if len(name) > MAX_NAME:
        raise CaptionError(f"names can be at most {MAX_NAME} characters")
    return name


def check_template(template: str) -> str:
    template = template.strip()
    if not template:
        raise CaptionError("template can't be empty")
    if len(template) > MAX_TEMPLATE:
        raise CaptionError(f"templates can be at most {MAX_TEMPLATE} characters")
    return template


class CaptionService:
    def __init__(
        self,
        presets: PresetRepository,
        hashtags: HashtagRepository,
        media: MediaRepository,
        settings: SettingsService,
        rng: random.Random | None = None,
    ) -> None:
        self.presets = presets
        self.hashtags = hashtags
        self.media = media
        self.settings = settings
        self.rng = rng or random.Random()

    async def choose_preset(self) -> CaptionPreset | None:
        s = self.settings.current
        if s.caption_mode == "none":
            return None
        if s.caption_mode == "random":
            presets = await self.presets.list()
            return self.rng.choice(presets) if presets else None
        if s.default_preset_id:
            return await self.presets.get(s.default_preset_id)
        return None

    async def default_hashtags(self) -> HashtagGroup | None:
        gid = self.settings.current.default_hashtag_group_id
        return await self.hashtags.get(gid) if gid else None

    async def initial_caption(self, ctx: CaptionContext) -> str:
        preset = await self.choose_preset()
        caption = render_template(preset.template, ctx) if preset else ""
        group = await self.default_hashtags()
        if group:
            caption = append_hashtags(caption, group.tags)
        return caption[:MAX_CAPTION]

    # ---- per-video edits ---------------------------------------------------------------

    async def set_custom(self, media_id: int, text: str) -> MediaItem:
        item = await self.media.require(media_id)
        caption = check_caption(render_template(text, CaptionContext.from_item(item)))
        return await self.media.set_caption(media_id, caption)

    async def apply_preset(self, media_id: int, preset_id: int) -> MediaItem:
        item = await self.media.require(media_id)
        preset = await self.presets.get(preset_id)
        if preset is None:
            raise CaptionError("that preset no longer exists")
        caption = render_template(preset.template, CaptionContext.from_item(item))
        group = await self.default_hashtags()
        if group:
            caption = append_hashtags(caption, group.tags)
        return await self.media.set_caption(media_id, check_caption(caption))

    async def add_hashtags(self, media_id: int, group_id: int) -> MediaItem:
        item = await self.media.require(media_id)
        group = await self.hashtags.get(group_id)
        if group is None:
            raise CaptionError("that hashtag group no longer exists")
        return await self.media.set_caption(
            media_id, check_caption(append_hashtags(item.caption, group.tags))
        )

    async def use_original(self, media_id: int) -> MediaItem:
        item = await self.media.require(media_id)
        if not item.original_caption:
            raise CaptionError("this video has no original caption")
        return await self.media.set_caption(media_id, item.original_caption[:MAX_CAPTION])

    async def clear(self, media_id: int) -> MediaItem:
        return await self.media.set_caption(media_id, "")

    # ---- presets & groups --------------------------------------------------------------

    async def create_preset(self, name: str, template: str) -> CaptionPreset:
        return await self.presets.create(check_name(name), check_template(template))

    async def update_preset(self, preset_id: int, template: str) -> CaptionPreset:
        return await self.presets.update(preset_id, template=check_template(template))

    async def edit_preset(
        self, preset_id: int, *, name: str | None = None, template: str | None = None
    ) -> CaptionPreset:
        return await self.presets.update(
            preset_id,
            name=check_name(name) if name is not None else None,
            template=check_template(template) if template is not None else None,
        )

    async def delete_preset(self, preset_id: int) -> None:
        await self.presets.delete(preset_id)
        if self.settings.current.default_preset_id == preset_id:
            await self.settings.update(default_preset_id=None)

    async def set_default_preset(self, preset_id: int | None) -> None:
        if preset_id is not None and await self.presets.get(preset_id) is None:
            raise CaptionError("that preset no longer exists")
        await self.settings.update(default_preset_id=preset_id)

    async def create_group(self, name: str, tags: str) -> HashtagGroup:
        return await self.hashtags.create(check_name(name), normalize_hashtags(tags))

    async def update_group(self, group_id: int, tags: str) -> HashtagGroup:
        return await self.hashtags.update(group_id, tags=normalize_hashtags(tags))

    async def edit_group(
        self, group_id: int, *, name: str | None = None, tags: str | None = None
    ) -> HashtagGroup:
        return await self.hashtags.update(
            group_id,
            name=check_name(name) if name is not None else None,
            tags=normalize_hashtags(tags) if tags is not None else None,
        )

    async def delete_group(self, group_id: int) -> None:
        await self.hashtags.delete(group_id)
        if self.settings.current.default_hashtag_group_id == group_id:
            await self.settings.update(default_hashtag_group_id=None)

    async def set_default_group(self, group_id: int | None) -> None:
        if group_id is not None and await self.hashtags.get(group_id) is None:
            raise CaptionError("that hashtag group no longer exists")
        await self.settings.update(default_hashtag_group_id=group_id)

    async def seed_defaults(self) -> None:
        """First run only: a credit preset (default) and an example hashtag group."""
        if self.settings.current.seeded:
            return
        if not await self.presets.list():
            preset = await self.presets.create("Credit", "Credit: {creator}")
            await self.settings.update(default_preset_id=preset.id)
        if not await self.hashtags.list():
            await self.hashtags.create("Memes", "#memes #funny #reels")
        await self.settings.update(seeded=True)
