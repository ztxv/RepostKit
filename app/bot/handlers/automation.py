"""Publishing automation in the classic dashboard (V2.4): mode, pause/resume, settings,
scheduled list and per-video automatic scheduling. Works even when the Mini App or its
tunnel is unavailable (/pause and /resume are plain commands)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from aiogram import F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot import automation_views as views
from app.bot.callbacks import CONTEXTS, CTX_VIEW, Auto
from app.bot.handlers.util import delete_quietly, msg_of, safe_answer, show_item, show_screen
from app.bot.routes import Routes
from app.bot.states import Input
from app.context import AppContext
from app.database.models import MediaStatus, ScheduleStatus
from app.database.repositories import NotFound
from app.services.automation import AUTO_ORIGINS, AutomationError
from app.services.settings import (
    AUTO_CAPTION_MODES,
    DELAY_PRESETS,
    INTERVAL_PRESETS,
    MISSED_POLICIES,
    UPCOMING_LEAD_CHOICES,
    next_choice,
)
from app.utils.timeutil import fmt_local, next_local_time, parse_when, tomorrow_at, utcnow

router = Routes("automation")

SCHEDULE_HELP = (
    "Examples: <code>18:00</code>, <code>6pm</code>, <code>tomorrow 9am</code>, "
    "<code>2026-12-24 18:00</code>, <code>+2h</code>, <code>in 30m</code>, <code>+1d</code>."
)


async def menu_screen(app: AppContext) -> tuple:
    status = await app.automation.status()
    caption = await app.automation.describe_caption()
    return views.automation_screen(status, app.settings.current, caption, app.settings.current.tz)


async def _list_screen(app: AppContext) -> tuple:
    rows = []
    for sched in await app.repos.schedules.list_open(limit=100):
        item = await app.repos.media.get(sched.media_id)
        if item is not None:
            rows.append((sched, item))
    return views.schedule_list_screen(rows, app.settings.current.tz, app.automation.paused)


@router.message(Command("automation", "auto"))
async def cmd_automation(message: Message, state: FSMContext, app: AppContext) -> None:
    await state.set_state(None)
    text, kb = await menu_screen(app)
    await message.answer(text, reply_markup=kb)


@router.message(Command("pause"))
async def cmd_pause(message: Message, state: FSMContext, app: AppContext) -> None:
    await state.set_state(None)
    await app.automation.pause()
    await message.answer(
        "⏸️ <b>Automatic publishing paused.</b>\n"
        "Nothing new will be published automatically. Scheduled items keep their times; "
        "downloads, manual publishing and the rest of the bot work as usual.\n"
        "A publication that already started on Instagram can't be stopped.\n\n"
        "Send /resume to resume."
    )


@router.message(Command("resume"))
async def cmd_resume(message: Message, state: FSMContext, app: AppContext) -> None:
    await state.set_state(None)
    result = await app.automation.resume()
    await message.answer(_resume_text(result))


def _resume_text(result: dict) -> str:
    text = "▶️ <b>Automatic publishing resumed.</b>"
    if result["overdue"]:
        policy = {
            "hold": "they'll be held for your review",
            "publish": "they'll publish one at a time, spaced out",
            "cancel": "they'll be canceled (videos kept)",
        }[result["policy"]]
        text += f"\n⚠️ {result['overdue']} publication(s) are overdue — {policy}."
    return text


def _ctx(data: Auto) -> str:
    return data.c if data.c in CONTEXTS else CTX_VIEW


PRESET_TIMES = {
    1: lambda tz, now: now + timedelta(minutes=15),
    2: lambda tz, now: now + timedelta(hours=1),
    3: lambda tz, now: now + timedelta(hours=3),
    4: lambda tz, now: next_local_time(tz, 20, now=now),
    5: lambda tz, now: tomorrow_at(tz, 9, now=now),
    6: lambda tz, now: tomorrow_at(tz, 18, now=now),
}


async def _confirm(
    cb: CallbackQuery, app: AppContext, media_id: int, when: datetime, ctx: str
) -> None:
    item = await app.repos.media.get(media_id)
    if item is None:
        await safe_answer(cb, "This video no longer exists.", alert=True)
        return
    _acct, name, _state = await app.automation.destination()
    await show_screen(
        cb, app, *views.confirm_schedule_screen(item, when, name, app.settings.current.tz, ctx)
    )
    await safe_answer(cb)


@router.callback_query(Auto.filter())
async def on_auto(
    cb: CallbackQuery, callback_data: Auto, state: FSMContext, app: AppContext
) -> None:
    a, v = callback_data.a, callback_data.v
    auto = app.automation
    s = app.settings.current
    toast: str | None = None
    try:
        if a == "menu":
            await state.set_state(None)
        elif a == "mode":
            mode = views.MODES[v] if 0 <= v < len(views.MODES) else "manual"
            if mode == s.automation_mode:
                await safe_answer(cb, "Already selected.")
                return
            if mode == "manual":
                pending = sum(
                    1
                    for x in await app.repos.schedules.list_by_status(
                        [ScheduleStatus.SCHEDULED, ScheduleStatus.PAUSED, ScheduleStatus.HELD]
                    )
                    if x.origin in AUTO_ORIGINS
                )
                if pending:
                    await show_screen(cb, app, *views.manual_choice_screen(pending))
                    await safe_answer(cb)
                    return
                await auto.set_mode("manual")
                toast = "Manual Review — nothing publishes automatically."
            else:
                summary = await auto.activation_summary(mode)
                if not summary["account_configured"]:
                    await safe_answer(
                        cb, "Instagram publishing isn't configured (see /instagram).", alert=True
                    )
                    return
                await show_screen(cb, app, *views.confirm_mode_screen(summary))
                await safe_answer(cb)
                return
        elif a == "mode_ok":
            mode = views.MODES[v] if 0 < v < len(views.MODES) else None
            if mode is None:
                await safe_answer(cb, "Unknown mode.")
                return
            await auto.set_mode(mode, confirmed=True)
            toast = "Enabled for links you send from now on."
        elif a == "manual":
            result = await auto.set_mode("manual", cancel_existing=v == 0)
            toast = (
                f"Manual Review · {result['canceled']} schedule(s) canceled"
                if v == 0
                else "Manual Review · schedules kept"
            )
        elif a == "pause":
            await auto.pause()
            toast = "Automatic publishing paused."
        elif a == "resume":
            result = await auto.resume()
            toast = f"Resumed · {result['overdue']} overdue" if result["overdue"] else "Resumed."
        elif a == "delay":
            await app.settings.update(
                automation_delay_minutes=next_choice(DELAY_PRESETS, s.automation_delay_minutes)
            )
        elif a == "intv":
            await app.settings.update(
                automation_interval_minutes=next_choice(
                    INTERVAL_PRESETS, s.automation_interval_minutes
                )
            )
        elif a == "cap":
            await app.settings.update(
                automation_caption=next_choice(AUTO_CAPTION_MODES, s.automation_caption)
            )
            if app.settings.current.automation_caption == "preset" and not (
                s.automation_preset_id or s.default_preset_id
            ):
                toast = "Pick the preset in the Mini App, or the default preset is used."
            if (
                app.settings.current.automation_caption == "preset"
                and not s.automation_preset_id
                and s.default_preset_id
            ):
                await app.settings.update(automation_preset_id=s.default_preset_id)
        elif a == "miss":
            await app.settings.update(
                automation_missed_policy=next_choice(MISSED_POLICIES, s.automation_missed_policy)
            )
        elif a == "lead":
            await app.settings.update(
                automation_upcoming_minutes=next_choice(
                    UPCOMING_LEAD_CHOICES, s.automation_upcoming_minutes
                )
            )
        elif a == "list":
            await show_screen(cb, app, *(await _list_screen(app)))
            await safe_answer(cb)
            return
        else:
            await _per_item(cb, callback_data, state, app)
            return
    except AutomationError as exc:
        await safe_answer(cb, f"⚠️ {exc.message}", alert=True)
        return
    await show_screen(cb, app, *(await menu_screen(app)))
    await safe_answer(cb, toast)


async def _per_item(cb: CallbackQuery, data: Auto, state: FSMContext, app: AppContext) -> None:
    a, mid, ctx = data.a, data.id, _ctx(data)
    auto = app.automation
    tz = app.settings.current.tz
    item = await app.repos.media.get(mid)
    if item is None:
        await safe_answer(cb, "This video no longer exists.", alert=True)
        return
    sched = await app.repos.schedules.open_for(mid)
    try:
        if a == "pick":
            if not app.publishing.configured:
                await safe_answer(cb, "Instagram publishing isn't configured.", alert=True)
                return
            await show_screen(cb, app, *views.pick_time_screen(item, sched, tz, ctx))
            await safe_answer(cb)
            return
        if a == "at":
            fn = PRESET_TIMES.get(data.v)
            if fn is None:
                await safe_answer(cb, "Unknown option.")
                return
            await _confirm(cb, app, mid, fn(tz, utcnow()).replace(second=0), ctx)
            return
        if a == "custom":
            msg = msg_of(cb)
            prompt = await app.presenter.bot.send_message(
                cb.from_user.id,
                f"🤖 Send the time to publish video #{mid} automatically "
                f"(time zone <code>{tz.key}</code>).\n{SCHEDULE_HELP}\nSend /cancel to abort.",
            )
            await state.set_state(Input.auto_time)
            await state.update_data(
                media_id=mid,
                ctx=ctx,
                prompt_msg=prompt.message_id,
                card_chat=msg.chat.id if msg else None,
            )
            await safe_answer(cb)
            return
        if a == "ok":
            when = datetime.fromtimestamp(data.v * 60, UTC)
            done = await auto.schedule_individual(mid, when)
            item = await app.repos.media.require(mid)
            await show_item(cb, app, item, ctx, note=f"🤖 Publishes {fmt_local(done.when, tz)}")
            await safe_answer(cb, "Automatic publication scheduled")
            return
        if sched is None:
            await safe_answer(cb, "This video has no automatic schedule.", alert=True)
            return
        if a == "x":
            await auto.cancel(sched.id)
            note = "🛑 Automatic publication canceled (video kept)"
        elif a == "ipause":
            await auto.pause_item(sched.id)
            note = "⏸️ Automatic publication paused"
        elif a == "iresume":
            await auto.resume_item(sched.id)
            note = "▶️ Automatic publication resumed"
        elif a == "review":
            if item.media_status == MediaStatus.QUEUED:
                item = await app.queue.to_review(mid)
            else:
                await auto.cancel(sched.id)
            note = "📝 Returned to manual review"
        else:
            await safe_answer(cb, "Unknown action.")
            return
    except AutomationError as exc:
        await safe_answer(cb, f"⚠️ {exc.message}", alert=True)
        return
    except (NotFound, ValueError) as exc:
        await safe_answer(cb, f"⚠️ {exc}", alert=True)
        return
    item = await app.repos.media.require(mid)
    await show_item(cb, app, item, ctx, note=note)
    await safe_answer(cb, note)


@router.message(Input.auto_time, F.text)
async def on_auto_time(message: Message, state: FSMContext, app: AppContext) -> None:
    data = await state.get_data()
    tz = app.settings.current.tz
    try:
        when = parse_when(message.text or "", tz)
        item = await app.repos.media.require(int(data["media_id"]))
    except ValueError as exc:
        await message.answer(f"⚠️ {exc}.\n{SCHEDULE_HELP}\nTry again, or /cancel.")
        return
    except (NotFound, KeyError):
        await state.set_state(None)
        await message.answer("This video no longer exists.")
        return
    await state.set_state(None)
    await delete_quietly(message.bot, message.chat.id, data.get("prompt_msg"))  # type: ignore[arg-type]
    await delete_quietly(message.bot, message.chat.id, message.message_id)  # type: ignore[arg-type]
    _acct, name, _st = await app.automation.destination()
    text, kb = views.confirm_schedule_screen(item, when, name, tz, data.get("ctx", CTX_VIEW))
    await message.answer(text, reply_markup=kb)


@router.message(Input.auto_time)
async def on_auto_time_not_text(message: Message) -> None:
    await message.answer("Please send a time as text, or /cancel.")
