"""Commands and top-level navigation."""

from __future__ import annotations

from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot import screens
from app.bot.callbacks import Lib, Nav
from app.bot.handlers.util import delete_quietly, safe_answer, show_review, show_screen
from app.bot.miniapp import mini_app_url, miniapp_mode
from app.bot.routes import Routes
from app.context import AppContext

router = Routes("common")


async def _send(message: Message, screen: tuple) -> None:
    text, kb = screen
    await message.answer(text, reply_markup=kb)


@router.message(CommandStart())
@router.message(Command("menu"))
async def cmd_menu(message: Message, state: FSMContext, app: AppContext) -> None:
    await state.set_state(None)
    # Mini App mode shows a compact launcher instead of the full dashboard.
    screen = await (screens.launcher(app) if miniapp_mode(app) else screens.dashboard(app))
    sent = await message.answer(screen[0], reply_markup=screen[1])
    await app.presenter.tag(sent, "dashboard")
    await app.chat.previous_dashboards(message.chat.id, keep=sent.message_id)


@router.message(Command("classic", "dashboard"))
async def cmd_classic(message: Message, state: FSMContext, app: AppContext) -> None:
    """The classic dashboard — always available, whichever interface mode is selected."""
    await state.set_state(None)
    text, kb = await screens.dashboard(app)
    sent = await message.answer(text, reply_markup=kb)
    await app.presenter.tag(sent, "dashboard")
    await app.chat.previous_dashboards(message.chat.id, keep=sent.message_id)


@router.message(Command("app"))
async def cmd_app(message: Message, state: FSMContext, app: AppContext) -> None:
    await state.set_state(None)
    if mini_app_url(app) is None:
        await app.presenter.send_temp(
            message.chat.id,
            "📱 The Mini App isn't set up on this RepostKit yet.\n\n"
            "It's optional: set <code>MINI_APP_ENABLED=true</code> and "
            "<code>MINI_APP_PUBLIC_URL</code> in .env (see docs/MINI_APP.md) and restart. "
            "The classic interface keeps working: /menu",
        )
        return
    text, kb = await screens.launcher(app)
    sent = await message.answer(text, reply_markup=kb)
    await app.presenter.tag(sent, "dashboard")


@router.message(Command("help"))
async def cmd_help(message: Message, state: FSMContext) -> None:
    await state.set_state(None)
    await _send(message, screens.help_screen())


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext, app: AppContext) -> None:
    current = await state.get_state()
    data = await state.get_data()
    await state.set_state(None)
    prompt = data.get("prompt_msg")
    if prompt:
        await delete_quietly(message.bot, message.chat.id, prompt)  # type: ignore[arg-type]
    await app.presenter.send_temp(
        message.chat.id, "✖️ Cancelled." if current else "Nothing to cancel. Open /menu."
    )


@router.message(Command("cleanup"))
async def cmd_cleanup(message: Message, state: FSMContext, app: AppContext) -> None:
    await state.set_state(None)
    text, kb = await screens.chat_cleanup_confirm(app, message.chat.id, None)
    sent = await message.answer(text, reply_markup=kb)
    await app.presenter.tag(sent, "temp")


@router.message(Command("review"))
async def cmd_review(message: Message, state: FSMContext, app: AppContext) -> None:
    await state.set_state(None)
    await show_review(None, app, 0, chat_id=message.chat.id)


@router.message(Command("queue"))
async def cmd_queue(message: Message, state: FSMContext, app: AppContext) -> None:
    await state.set_state(None)
    await _send(message, await screens.queue(app))


@router.message(Command("library"))
async def cmd_library(message: Message, state: FSMContext, app: AppContext) -> None:
    await state.set_state(None)
    await state.update_data(lib=Lib().model_dump())
    await _send(message, await screens.library(app, Lib()))


@router.message(Command("history"))
async def cmd_history(message: Message, state: FSMContext, app: AppContext) -> None:
    await state.set_state(None)
    await _send(message, await screens.history(app))


@router.message(Command("captions"))
async def cmd_captions(message: Message, state: FSMContext, app: AppContext) -> None:
    await state.set_state(None)
    await _send(message, await screens.captions(app))


@router.message(Command("settings"))
async def cmd_settings(message: Message, state: FSMContext, app: AppContext) -> None:
    await state.set_state(None)
    await _send(message, screens.settings_screen(app))


@router.message(Command("health", "diagnostics"))
async def cmd_health(message: Message, state: FSMContext, app: AppContext) -> None:
    await state.set_state(None)
    await _send(message, await screens.diagnostics(app))


@router.callback_query(Nav.filter())
async def on_nav(cb: CallbackQuery, callback_data: Nav, state: FSMContext, app: AppContext) -> None:
    to = callback_data.to
    if to == "noop":
        await safe_answer(cb)
        return
    await state.set_state(None)
    toast = None
    if to == "home":
        shown = await show_screen(cb, app, *(await screens.dashboard(app)))
        await app.presenter.tag(shown, "dashboard")
    elif to == "review":
        toast = await show_review(cb, app, 0)
    elif to == "queue":
        await show_screen(cb, app, *(await screens.queue(app)))
    elif to in ("library", "libback"):
        data = await state.get_data()
        f = Lib(**data["lib"]) if to == "libback" and data.get("lib") else Lib()
        await state.update_data(lib=f.model_dump())
        await show_screen(cb, app, *(await screens.library(app, f)))
    elif to == "history":
        await show_screen(cb, app, *(await screens.history(app)))
    elif to == "activity":
        await show_screen(cb, app, *(await screens.activity(app)))
    elif to == "failed":
        await show_screen(cb, app, *(await screens.failed_jobs(app)))
    elif to == "captions":
        await show_screen(cb, app, *(await screens.captions(app)))
    elif to == "settings":
        await show_screen(cb, app, *screens.settings_screen(app))
    elif to == "storage":
        await show_screen(cb, app, *(await screens.storage_screen(app)))
    elif to == "diag":
        await safe_answer(cb, "Running checks…")
        await show_screen(cb, app, *(await screens.diagnostics(app)))
        return
    elif to == "help":
        await show_screen(cb, app, *screens.help_screen())
    elif to == "ig":
        from app.bot.handlers.publish import instagram_status_screen

        await show_screen(cb, app, *(await instagram_status_screen(app)))
    else:
        await safe_answer(cb, "Unknown screen.")
        return
    await safe_answer(cb, toast)
