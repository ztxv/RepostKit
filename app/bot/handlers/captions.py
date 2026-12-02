"""Caption presets and hashtag groups management."""

from __future__ import annotations

from aiogram import F
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot import screens
from app.bot.callbacks import Cap
from app.bot.handlers.util import delete_quietly, msg_of, safe_answer, show_screen
from app.bot.routes import Routes
from app.bot.states import Input
from app.context import AppContext
from app.services.captions import VARIABLES, CaptionError, check_name
from app.services.settings import CAPTION_MODES, next_choice
from app.utils.text import esc

router = Routes("captions")

VARS_HELP = "Variables: " + " ".join(f"<code>{{{v}}}</code>" for v in VARIABLES)


async def _prompt(cb: CallbackQuery, state: FSMContext, st, text: str, **data) -> None:  # type: ignore[no-untyped-def]
    msg = msg_of(cb)
    sent = await cb.bot.send_message(msg.chat.id if msg else cb.from_user.id, text)  # type: ignore[union-attr]
    await state.set_state(st)
    await state.update_data(prompt_msg=sent.message_id, **data)


@router.callback_query(Cap.filter())
async def on_cap(cb: CallbackQuery, callback_data: Cap, state: FSMContext, app: AppContext) -> None:
    a, cid = callback_data.a, callback_data.id
    svc = app.captions
    try:
        if a == "mode":
            mode = next_choice(CAPTION_MODES, app.settings.current.caption_mode)
            await app.settings.update(caption_mode=mode)
            await show_screen(cb, app, *(await screens.captions(app)))
        # ---- presets
        elif a == "pv":
            preset = await app.repos.presets.get(cid)
            if preset is None:
                await safe_answer(cb, "That preset no longer exists.", alert=True)
                return
            await show_screen(cb, app, *screens.preset_detail(app, preset))
        elif a == "pn":
            await _prompt(
                cb,
                state,
                Input.preset_name,
                "📝 Send a short <b>name</b> for the new preset (or /cancel).",
            )
        elif a == "pe":
            preset = await app.repos.presets.get(cid)
            if preset is None:
                await safe_answer(cb, "That preset no longer exists.", alert=True)
                return
            await _prompt(
                cb,
                state,
                Input.preset_template,
                f"✏️ Send the new template for <b>{esc(preset.name)}</b>.\n{VARS_HELP}\n"
                f"Current:\n<pre>{esc(preset.template)}</pre>\n/cancel to keep it.",
                preset_id=preset.id,
            )
        elif a == "pd":
            preset = await app.repos.presets.get(cid)
            if preset is None:
                await safe_answer(cb, "That preset no longer exists.", alert=True)
                return
            await show_screen(
                cb,
                app,
                *screens.confirm(
                    f"🗑️ Delete preset <b>{esc(preset.name)}</b>?",
                    Cap(a="pdy", id=cid).pack(),
                    Cap(a="pv", id=cid).pack(),
                ),
            )
        elif a == "pdy":
            await svc.delete_preset(cid)
            await show_screen(cb, app, *(await screens.captions(app)))
            await safe_answer(cb, "Preset deleted")
            return
        elif a in ("pdef", "pundef"):
            await svc.set_default_preset(cid if a == "pdef" else None)
            preset = await app.repos.presets.get(cid)
            if preset:
                await show_screen(cb, app, *screens.preset_detail(app, preset))
        # ---- hashtag groups
        elif a == "hl":
            await show_screen(cb, app, *(await screens.groups(app)))
        elif a == "hv":
            group = await app.repos.hashtags.get(cid)
            if group is None:
                await safe_answer(cb, "That group no longer exists.", alert=True)
                return
            await show_screen(cb, app, *screens.group_detail(app, group))
        elif a == "hn":
            await _prompt(
                cb,
                state,
                Input.group_name,
                "#️⃣ Send a short <b>name</b> for the new hashtag group (or /cancel).",
            )
        elif a == "he":
            group = await app.repos.hashtags.get(cid)
            if group is None:
                await safe_answer(cb, "That group no longer exists.", alert=True)
                return
            await _prompt(
                cb,
                state,
                Input.group_tags,
                f"✏️ Send the hashtags for <b>{esc(group.name)}</b>, separated by spaces "
                f"(e.g. <code>#memes #funny</code>).\nCurrent: <code>{esc(group.tags)}</code>\n"
                "/cancel to keep them.",
                group_id=group.id,
            )
        elif a == "hd":
            group = await app.repos.hashtags.get(cid)
            if group is None:
                await safe_answer(cb, "That group no longer exists.", alert=True)
                return
            await show_screen(
                cb,
                app,
                *screens.confirm(
                    f"🗑️ Delete hashtag group <b>{esc(group.name)}</b>?",
                    Cap(a="hdy", id=cid).pack(),
                    Cap(a="hv", id=cid).pack(),
                ),
            )
        elif a == "hdy":
            await svc.delete_group(cid)
            await show_screen(cb, app, *(await screens.groups(app)))
            await safe_answer(cb, "Group deleted")
            return
        elif a in ("hdef", "hundef"):
            await svc.set_default_group(cid if a == "hdef" else None)
            group = await app.repos.hashtags.get(cid)
            if group:
                await show_screen(cb, app, *screens.group_detail(app, group))
        else:
            await safe_answer(cb, "Unknown action.")
            return
    except CaptionError as exc:
        await safe_answer(cb, f"⚠️ {exc}", alert=True)
        return
    await safe_answer(cb)


async def _finish(message: Message, state: FSMContext) -> dict:
    data = await state.get_data()
    await state.set_state(None)
    await delete_quietly(message.bot, message.chat.id, data.get("prompt_msg"))  # type: ignore[arg-type]
    await delete_quietly(message.bot, message.chat.id, message.message_id)  # type: ignore[arg-type]
    return data


@router.message(Input.preset_name, F.text)
async def on_preset_name(message: Message, state: FSMContext) -> None:
    try:
        name = check_name(message.text or "")
    except CaptionError as exc:
        await message.answer(f"⚠️ {exc}. Try again, or /cancel.")
        return
    data = await state.get_data()
    await delete_quietly(message.bot, message.chat.id, data.get("prompt_msg"))  # type: ignore[arg-type]
    sent = await message.answer(
        f"📝 Now send the caption <b>template</b> for “{esc(name)}”.\n{VARS_HELP}\n"
        "Example: <code>Credit: {creator} 🎥</code>\n/cancel to abort."
    )
    await state.set_state(Input.preset_template)
    await state.update_data(name=name, preset_id=None, prompt_msg=sent.message_id)


@router.message(Input.preset_template, F.text)
async def on_preset_template(message: Message, state: FSMContext, app: AppContext) -> None:
    data = await state.get_data()
    try:
        if data.get("preset_id"):
            preset = await app.captions.update_preset(int(data["preset_id"]), message.text or "")
        else:
            preset = await app.captions.create_preset(
                data.get("name", "Preset"), message.text or ""
            )
    except CaptionError as exc:
        await message.answer(f"⚠️ {exc}. Try again, or /cancel.")
        return
    await _finish(message, state)
    text, kb = screens.preset_detail(app, preset)
    await message.answer("✅ Preset saved.\n\n" + text, reply_markup=kb)


@router.message(Input.group_name, F.text)
async def on_group_name(message: Message, state: FSMContext) -> None:
    try:
        name = check_name(message.text or "")
    except CaptionError as exc:
        await message.answer(f"⚠️ {exc}. Try again, or /cancel.")
        return
    data = await state.get_data()
    await delete_quietly(message.bot, message.chat.id, data.get("prompt_msg"))  # type: ignore[arg-type]
    sent = await message.answer(
        f"#️⃣ Now send the hashtags for “{esc(name)}”, separated by spaces "
        "(e.g. <code>#memes #funny #reels</code>).\n/cancel to abort."
    )
    await state.set_state(Input.group_tags)
    await state.update_data(name=name, group_id=None, prompt_msg=sent.message_id)


@router.message(Input.group_tags, F.text)
async def on_group_tags(message: Message, state: FSMContext, app: AppContext) -> None:
    data = await state.get_data()
    try:
        if data.get("group_id"):
            group = await app.captions.update_group(int(data["group_id"]), message.text or "")
        else:
            group = await app.captions.create_group(data.get("name", "Group"), message.text or "")
    except CaptionError as exc:
        await message.answer(f"⚠️ {exc}. Try again, or /cancel.")
        return
    await _finish(message, state)
    text, kb = screens.group_detail(app, group)
    await message.answer("✅ Hashtag group saved.\n\n" + text, reply_markup=kb)


@router.message(Input.preset_name)
@router.message(Input.preset_template)
@router.message(Input.group_name)
@router.message(Input.group_tags)
async def on_not_text(message: Message) -> None:
    await message.answer("Please send text, or /cancel.")
