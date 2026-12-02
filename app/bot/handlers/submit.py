"""Link submission: any message containing a TikTok/Instagram URL starts a download job."""

from __future__ import annotations

from aiogram import F
from aiogram.filters import StateFilter
from aiogram.types import Message

from app.bot.cards import job_status_text
from app.bot.routes import Routes
from app.context import AppContext
from app.utils.text import esc, truncate

router = Routes("submit")

HINT = (
    "📎 Send me a <b>TikTok</b> or <b>Instagram</b> video link to collect it — "
    "share it from the app or paste it here.\nOpen /menu for the dashboard."
)


def _entity_urls(message: Message) -> list[str]:
    entities = list(message.entities or []) + list(message.caption_entities or [])
    return [e.url for e in entities if e.type == "text_link" and e.url]


@router.message(StateFilter(None), F.text | F.caption)
async def on_text(message: Message, app: AppContext) -> None:
    text = message.text or message.caption or ""
    if text.startswith("/"):
        await message.answer("Unknown command. Open /help for the list of commands.")
        return
    links, rejected = app.parser.parse_message(text, _entity_urls(message))
    if not links:
        if rejected:
            await message.answer(
                f"🚫 <b>Unsupported link</b>\n<code>{esc(truncate(rejected[0], 200))}</code>\n\n"
                "RepostKit V1 supports TikTok videos and Instagram Reels / video posts."
            )
        else:
            await message.answer(HINT)
        return
    for link in links:
        in_flight = await app.downloads.find_in_flight(link)
        if in_flight is not None:
            await message.answer(f"⏳ This link is already being processed (job #{in_flight.id}).")
            continue
        job = await app.downloads.submit(link, message.chat.id)
        status = await message.answer(job_status_text(job))
        await app.repos.jobs.update(job.id, status_message_id=status.message_id)
        app.downloads.start(job.id)


@router.message(StateFilter(None))
async def on_other(message: Message) -> None:
    await message.answer(HINT)
