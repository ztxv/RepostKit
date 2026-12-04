"""Link submission: any message containing a supported video URL starts a download job."""

from __future__ import annotations

from aiogram import F
from aiogram.filters import StateFilter
from aiogram.types import Message

from app.bot.cards import job_status_text
from app.bot.routes import Routes
from app.context import AppContext
from app.downloaders import PLATFORM_EMOJI, platform_name
from app.services.settings import NOTIFY, OFF
from app.utils.text import esc, truncate

router = Routes("submit")

HINT = (
    "📎 Send me a <b>TikTok</b>, <b>Instagram</b>, <b>X (Twitter)</b> or <b>Reddit</b> video "
    "link to collect it — share it from the app or paste it here.\nOpen /menu for the dashboard."
)


def _entity_urls(message: Message) -> list[str]:
    entities = list(message.entities or []) + list(message.caption_entities or [])
    return [e.url for e in entities if e.type == "text_link" and e.url]


@router.message(StateFilter(None), F.text | F.caption)
async def on_text(message: Message, app: AppContext) -> None:
    text = message.text or message.caption or ""
    p = app.presenter
    if text.startswith("/"):
        await p.send_temp(message.chat.id, "Unknown command. Open /help for the list of commands.")
        return
    links, rejected = app.parser.parse_message(text, _entity_urls(message))
    if not links:
        if rejected:
            await p.send_temp(
                message.chat.id,
                f"🚫 <b>Unsupported link</b>\n<code>{esc(truncate(rejected[0], 200))}</code>\n\n"
                "RepostKit supports TikTok videos, Instagram Reels / video posts, "
                "X (Twitter) posts with video and Reddit-hosted videos.",
            )
        else:
            await p.send_temp(message.chat.id, HINT)
        return
    mode = app.settings.current.notify_download_started
    for link in links:
        reason = app.parser.adapter_for(link.platform).unavailable_reason()
        if reason:
            await p.send_temp(
                message.chat.id,
                f"{PLATFORM_EMOJI.get(link.platform, '🔗')} <b>{esc(platform_name(link.platform))} "
                f"link recognised</b>\n\n{esc(reason)}",
            )
            continue
        in_flight = await app.downloads.find_in_flight(link)
        if in_flight is not None:
            await p.send_temp(
                message.chat.id,
                f"⏳ This link is already being processed (job #{in_flight.id}).",
                disable_notification=True,
            )
            continue
        job = await app.downloads.submit(link, message.chat.id)
        if app.settings.current.delete_link_messages and len(links) == 1:
            # The owner opted in: their own link message is removed once it is handled.
            await app.chat.track(message.chat.id, message.message_id, "link", job_id=job.id)
        if mode != OFF:
            status = await message.answer(job_status_text(job), disable_notification=mode != NOTIFY)
            await p.tag(status, "status", job_id=job.id)
            await app.repos.jobs.update(job.id, status_message_id=status.message_id)
        app.downloads.start(job.id)


@router.message(StateFilter(None))
async def on_other(message: Message, app: AppContext) -> None:
    await app.presenter.send_temp(message.chat.id, HINT)
