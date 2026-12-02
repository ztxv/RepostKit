"""Instagram publishing actions. Every publication starts with an explicit confirmation."""

from __future__ import annotations

import logging

from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.bot.callbacks import CONTEXTS, CTX_VIEW, Act, Pub
from app.bot.handlers.util import msg_of, safe_answer, show_item, show_screen
from app.bot.publishing_views import (
    error_details,
    finish_confirm,
    instagram_screen,
    publication_detail,
    publish_confirm,
)
from app.bot.routes import Routes
from app.context import AppContext
from app.database.models import PublicationStatus
from app.database.repositories import NotFound, OpenPublicationExists
from app.services.publishing import CONNECTED, VERIFIED, PublishError

log = logging.getLogger(__name__)
router = Routes("publish")


async def instagram_status_screen(app: AppContext):  # type: ignore[no-untyped-def]
    repo = app.repos.publications
    client = app.publishing.client
    return instagram_screen(
        await app.publishing.connection_status(),
        login_type=client.login_type if client else None,
        api_version=getattr(client, "api_version", None),
        in_progress=await repo.count_by_status(
            ["PREPARING", "UPLOADING", "PROCESSING", "PUBLISHING"]
        ),
        uncertain=await repo.list_by_status(["UNCERTAIN"], limit=5),
        failed=await repo.list_by_status(["FAILED"], limit=3),
        failed_total=await repo.count_by_status(["FAILED"]),
        last=await repo.last_published(),
        tz=app.settings.current.tz,
    )


@router.message(Command("instagram"))
async def cmd_instagram(message: Message, state: FSMContext, app: AppContext) -> None:
    await state.set_state(None)
    text, kb = await instagram_status_screen(app)
    await message.answer(text, reply_markup=kb)


async def _on_card(cb: CallbackQuery, app: AppContext, text: str, kb) -> None:  # type: ignore[no-untyped-def]
    msg = msg_of(cb)
    if msg is None:
        await app.presenter.bot.send_message(cb.from_user.id, text, reply_markup=kb)
    else:
        await app.presenter.show_on_card(msg, text, kb)


@router.callback_query(Pub.filter())
async def on_publish(cb: CallbackQuery, callback_data: Pub, app: AppContext) -> None:
    a = callback_data.a
    ctx = callback_data.c if callback_data.c in CONTEXTS else CTX_VIEW
    svc = app.publishing
    tz = app.settings.current.tz
    msg = msg_of(cb)
    chat_id = msg.chat.id if msg else cb.from_user.id

    if a == "conn":
        await safe_answer(cb, "Checking with Instagram…")
        await svc.check_connection()
        await show_screen(cb, app, *(await instagram_status_screen(app)))
        return

    if a in ("ask", "go"):
        if not svc.configured:
            await safe_answer(
                cb, "Instagram publishing isn't configured. See /instagram.", alert=True
            )
            return
        item = await app.repos.media.get(callback_data.id)
        if item is None:
            await safe_answer(cb, "This video no longer exists.", alert=True)
            return
        existing = await app.repos.publications.open_for(item.id)
        if existing is not None:
            # A repeated tap: never start anything, and don't add messages to the chat.
            await safe_answer(cb, "This video is already being published.")
            if a == "ask":
                await _on_card(cb, app, *publication_detail(existing, tz))
            return
        if a == "ask":
            plan = svc.plan(item)
            if not plan.ok:
                await safe_answer(cb, "Can't publish: " + "; ".join(plan.problems), alert=True)
                return
            status = await svc.connection_status()
            if status.state not in (CONNECTED, VERIFIED):
                # Confirm which account we'd publish to before asking the owner to confirm.
                status = await svc.check_connection()
            if not status.usable:
                await safe_answer(cb, f"Instagram: {status.label}. {status.detail}", alert=True)
                return
            client = svc.client
            text, kb = publish_confirm(
                item, plan, status, ctx, client.login_type if client else "facebook"
            )
            await _on_card(cb, app, text, kb)
            await safe_answer(cb)
            return
        try:
            pub = await svc.start(item.id, chat_id)
        except OpenPublicationExists:
            await safe_answer(cb, "This video is already being published.", alert=True)
            return
        except PublishError as exc:
            await safe_answer(cb, f"⚠️ {exc.message}", alert=True)
            return
        await safe_answer(cb, "📲 Publishing started…")
        fresh = await app.repos.media.require(item.id)
        await show_item(cb, app, fresh, ctx, note="📲 Publishing to Instagram…")
        log.info("Publication #%s started for video #%s", pub.id, item.id)
        return

    try:
        pub = await app.repos.publications.require(callback_data.id)
    except NotFound:
        await safe_answer(cb, "This publication no longer exists.", alert=True)
        return

    if a == "view":
        await show_screen(cb, app, *publication_detail(pub, tz))
        await safe_answer(cb)
    elif a == "err":
        await app.presenter.bot.send_message(cb.from_user.id, error_details(pub))
        await safe_answer(cb)
    elif a == "retry":
        if pub.pub_status != PublicationStatus.FAILED:
            await safe_answer(cb, "Only failed publications can be retried.", alert=True)
            return
        item = await app.repos.media.get(pub.media_id)
        if item is None:
            await safe_answer(cb, "This video no longer exists.", alert=True)
            return
        # A retry is a new publication and needs a fresh confirmation.
        await show_screen(cb, app, *_retry_confirm(app, item, ctx))
        await safe_answer(cb)
    elif a == "check":
        if pub.pub_status != PublicationStatus.UNCERTAIN:
            await show_screen(cb, app, *publication_detail(pub, tz))
            await safe_answer(cb)
            return
        await safe_answer(cb, "Asking Instagram…")
        pub = await svc.reconcile(pub.id)
        if pub.pub_status == PublicationStatus.UNCERTAIN and (
            pub.container_status or ""
        ).startswith("FINISHED"):
            await show_screen(cb, app, *finish_confirm(pub))
            return
        await show_screen(cb, app, *publication_detail(pub, tz))
    elif a == "finish":
        await show_screen(cb, app, *finish_confirm(pub))
        await safe_answer(cb)
    elif a == "finishyes":
        if pub.pub_status != PublicationStatus.UNCERTAIN:
            await show_screen(cb, app, *publication_detail(pub, tz))
            await safe_answer(cb, "Already resolved.")
            return
        await safe_answer(cb, "Finishing…")
        pub = await svc.reconcile(pub.id, finish=True)
        await show_screen(cb, app, *publication_detail(pub, tz))
    else:
        await safe_answer(cb, "Unknown action.")


def _retry_confirm(app: AppContext, item, ctx: str):  # type: ignore[no-untyped-def]
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(
            text="📲 Review & Publish", callback_data=Pub(a="ask", id=item.id, c=ctx).pack()
        ),
        InlineKeyboardButton(
            text="👁️ Open Video", callback_data=Act(a="view", id=item.id, c=ctx).pack()
        ),
    )
    return (
        f"🔁 <b>Retry publishing video #{item.id}?</b>\n\n"
        "The previous attempt did not publish anything. You'll see the final caption and "
        "account again before anything is posted.",
        kb.as_markup(),
    )
