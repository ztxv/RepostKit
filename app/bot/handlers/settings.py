"""Settings, time zone and storage management."""

from __future__ import annotations

from aiogram import F
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot import screens
from app.bot.callbacks import ChatC, Ntf, Set, Stor, Tz
from app.bot.handlers.util import delete_quietly, msg_of, safe_answer, show_screen
from app.bot.miniapp import apply_menu_button
from app.bot.routes import Routes
from app.bot.states import Input
from app.context import AppContext
from app.services.settings import (
    CARD_CLEANUP_CHOICES,
    CONCURRENCY_CHOICES,
    NOTIFICATION_EVENTS,
    PREVIEW_CHOICES,
    QUALITY_CHOICES,
    RETENTION_CHOICES,
    TEMP_MESSAGE_CHOICES,
    next_choice,
)
from app.utils.text import esc, fmt_size

router = Routes("settings")

_TOGGLES = {
    "dup": "duplicate_detection",
    "rem": "reminders_enabled",
    "err": "error_notifications",
    "ac": "auto_cleanup",
}


@router.callback_query(Set.filter())
async def on_setting(cb: CallbackQuery, callback_data: Set, app: AppContext) -> None:
    k = callback_data.k
    s = app.settings.current
    if k == "dq":
        await app.settings.update(download_quality=next_choice(QUALITY_CHOICES, s.download_quality))
    elif k == "pq":
        await app.settings.update(preview_quality=next_choice(PREVIEW_CHOICES, s.preview_quality))
    elif k in _TOGGLES:
        key = _TOGGLES[k]
        await app.settings.update(**{key: not getattr(s, key)})
    elif k == "ret":
        await app.settings.update(retention_days=next_choice(RETENTION_CHOICES, s.retention_days))
    elif k == "mcd":
        value = next_choice(CONCURRENCY_CHOICES, s.max_concurrent_downloads)
        await app.settings.update(max_concurrent_downloads=value)
        await app.downloads.limiter.poke()
    elif k == "cm":
        await show_screen(cb, app, *(await screens.captions(app)))
        await safe_answer(cb)
        return
    elif k == "tz":
        await show_screen(cb, app, *screens.timezone_menu(app))
        await safe_answer(cb)
        return
    elif k == "sto":
        await show_screen(cb, app, *(await screens.storage_screen(app)))
        await safe_answer(cb)
        return
    elif k == "ntf":
        await show_screen(cb, app, *screens.notifications_screen(app))
        await safe_answer(cb)
        return
    elif k == "chat":
        await show_screen(cb, app, *(await screens.chat_cleanup_screen(app, _chat_id(cb))))
        await safe_answer(cb)
        return
    elif k == "ui":
        if app.config.mini_app_url is None:
            await safe_answer(
                cb,
                "The Mini App isn't set up yet. Set MINI_APP_ENABLED=true and "
                "MINI_APP_PUBLIC_URL in .env (see docs/MINI_APP.md), then restart.",
                alert=True,
            )
            return
        mode = "classic" if s.interface_mode == "miniapp" else "miniapp"
        await app.settings.update(interface_mode=mode)
        await apply_menu_button(cb.bot, app)  # type: ignore[arg-type]
    elif k == "ig":
        from app.bot.handlers.publish import instagram_status_screen

        await show_screen(cb, app, *(await instagram_status_screen(app)))
        await safe_answer(cb)
        return
    else:
        await safe_answer(cb, "Unknown setting.")
        return
    await show_screen(cb, app, *screens.settings_screen(app))
    await safe_answer(cb, "Saved")


def _chat_id(cb: CallbackQuery) -> int:
    msg = msg_of(cb)
    return msg.chat.id if msg else cb.from_user.id


@router.callback_query(Ntf.filter())
async def on_notification(cb: CallbackQuery, callback_data: Ntf, app: AppContext) -> None:
    key = screens.NOTIFY_KEYS.get(callback_data.k)
    if key is None:
        await safe_answer(cb, "Unknown setting.")
        return
    modes = NOTIFICATION_EVENTS[key][1]
    await app.settings.update(**{key: next_choice(modes, app.settings.current.notify_mode(key))})
    await show_screen(cb, app, *screens.notifications_screen(app))
    await safe_answer(cb, "Saved")


@router.callback_query(ChatC.filter())
async def on_chat_cleanup(cb: CallbackQuery, callback_data: ChatC, app: AppContext) -> None:
    a = callback_data.a
    s = app.settings.current
    chat_id = _chat_id(cb)
    msg = msg_of(cb)
    keep = msg.message_id if msg else None
    toast: str | None = "Saved"
    if a == "tmp":
        await app.settings.update(
            temp_message_minutes=next_choice(TEMP_MESSAGE_CHOICES, s.temp_message_minutes)
        )
    elif a == "card":
        await app.settings.update(
            card_cleanup_hours=next_choice(CARD_CLEANUP_CHOICES, s.card_cleanup_hours)
        )
    elif a == "link":
        await app.settings.update(delete_link_messages=not s.delete_link_messages)
    elif a == "dash":
        await app.settings.update(replace_dashboard=not s.replace_dashboard)
    elif a == "ask":
        await show_screen(cb, app, *(await screens.chat_cleanup_confirm(app, chat_id, keep)))
        await safe_answer(cb)
        return
    elif a == "run":
        await safe_answer(cb, "🧽 Cleaning up…")
        result = await app.chat.cleanup_now(chat_id, [keep] if keep else [])
        summary = f"🧽 Removed {result.deleted} message(s)."
        if result.skipped_old:
            summary += f" {result.skipped_old} were too old for Telegram to delete."
        if result.failed:
            summary += f" {result.failed} couldn't be removed right now."
        text, kb = await screens.chat_cleanup_screen(app, chat_id)
        await show_screen(cb, app, f"{summary}\n\n{text}", kb)
        return
    elif a == "view":
        toast = None
    else:
        await safe_answer(cb, "Unknown action.")
        return
    await show_screen(cb, app, *(await screens.chat_cleanup_screen(app, chat_id)))
    await safe_answer(cb, toast)


@router.callback_query(Tz.filter())
async def on_tz(cb: CallbackQuery, callback_data: Tz, state: FSMContext, app: AppContext) -> None:
    if callback_data.i == -1:
        msg = msg_of(cb)
        sent = await cb.bot.send_message(  # type: ignore[union-attr]
            msg.chat.id if msg else cb.from_user.id,
            "🌍 Send an IANA time zone name, e.g. <code>Europe/Paris</code> or "
            "<code>America/Toronto</code> (or /cancel).",
        )
        await state.set_state(Input.timezone)
        await state.update_data(prompt_msg=sent.message_id)
        await safe_answer(cb)
        return
    if not 0 <= callback_data.i < len(screens.COMMON_TIMEZONES):
        await safe_answer(cb, "Unknown time zone.")
        return
    await app.settings.update(timezone=screens.COMMON_TIMEZONES[callback_data.i])
    await show_screen(cb, app, *screens.settings_screen(app))
    await safe_answer(cb, "Time zone saved")


@router.message(Input.timezone, F.text)
async def on_tz_input(message: Message, state: FSMContext, app: AppContext) -> None:
    name = (message.text or "").strip()
    try:
        await app.settings.update(timezone=name)
    except ValueError:
        await message.answer(
            f"⚠️ <code>{esc(name[:60])}</code> isn't a known time zone. "
            "Use a name like <code>Europe/London</code>, or /cancel."
        )
        return
    data = await state.get_data()
    await state.set_state(None)
    await delete_quietly(message.bot, message.chat.id, data.get("prompt_msg"))  # type: ignore[arg-type]
    text, kb = screens.settings_screen(app)
    await message.answer(
        f"✅ Time zone set to <code>{esc(name)}</code>.\n\n{text}", reply_markup=kb
    )


@router.callback_query(Stor.filter())
async def on_storage(cb: CallbackQuery, callback_data: Stor, app: AppContext) -> None:
    a = callback_data.a
    if a == "tmp":
        active = {job.id for job in await app.repos.jobs.active()}
        count, freed = app.storage.cleanup_temp(active, min_age_seconds=60)
        await show_screen(cb, app, *(await screens.storage_screen(app)))
        await safe_answer(cb, f"Removed {count} temporary item(s), freed {fmt_size(freed)}")
    elif a == "ret":
        items, size = await app.cleanup.retention_preview()
        if not items:
            await safe_answer(cb, "Nothing is eligible for cleanup.", alert=True)
            return
        await show_screen(
            cb,
            app,
            *screens.confirm(
                f"🧹 <b>Run retention cleanup?</b>\n\n{len(items)} rejected/published video(s) "
                f"older than {app.settings.current.retention_days} days will be discarded and "
                f"their files deleted ({fmt_size(size)}).\nSaved ⭐, pending, approved and queued "
                "videos are never touched.",
                Stor(a="rety").pack(),
                Stor(a="view").pack(),
                yes_label="🧹 Yes, clean up",
            ),
        )
        await safe_answer(cb)
    elif a == "rety":
        count, freed = await app.cleanup.run_retention()
        await show_screen(cb, app, *(await screens.storage_screen(app)))
        await safe_answer(cb, f"Removed {count} video(s), freed {fmt_size(freed)}")
    elif a == "view":
        await show_screen(cb, app, *(await screens.storage_screen(app)))
        await safe_answer(cb)
    else:
        await safe_answer(cb, "Unknown action.")


@router.message(Input.timezone)
async def on_tz_not_text(message: Message) -> None:
    await message.answer("Please send a time zone name, or /cancel.")
