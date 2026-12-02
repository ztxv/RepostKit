"""Library / queue / history lists and job (failure) actions."""

from __future__ import annotations

import contextlib
import logging

from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery

from app.bot import screens
from app.bot.callbacks import FPage, HPage, JobCB, Lib, QPage
from app.bot.cards import job_status_text
from app.bot.handlers.util import msg_of, safe_answer, show_screen
from app.bot.routes import Routes
from app.context import AppContext
from app.database.models import JobStatus
from app.utils.text import esc
from app.utils.timeutil import utcnow

log = logging.getLogger(__name__)
router = Routes("library")


@router.callback_query(Lib.filter())
async def on_library(
    cb: CallbackQuery, callback_data: Lib, state: FSMContext, app: AppContext
) -> None:
    await state.set_state(None)
    await state.update_data(lib=callback_data.model_dump())
    await show_screen(cb, app, *(await screens.library(app, callback_data)))
    await safe_answer(cb)


@router.callback_query(QPage.filter())
async def on_queue(cb: CallbackQuery, callback_data: QPage, app: AppContext) -> None:
    await show_screen(cb, app, *(await screens.queue(app, callback_data.pg)))
    await safe_answer(cb)


@router.callback_query(HPage.filter())
async def on_history(cb: CallbackQuery, callback_data: HPage, app: AppContext) -> None:
    await show_screen(cb, app, *(await screens.history(app, callback_data.pg)))
    await safe_answer(cb)


@router.callback_query(FPage.filter())
async def on_failed(cb: CallbackQuery, callback_data: FPage, app: AppContext) -> None:
    await show_screen(cb, app, *(await screens.failed_jobs(app, callback_data.pg)))
    await safe_answer(cb)


async def send_report(cb: CallbackQuery, app: AppContext) -> None:
    await safe_answer(cb, "📤 Building diagnostic report…")
    report = await app.diagnostics.build_report()
    name = f"repostkit-diagnostics-{utcnow():%Y%m%d-%H%M%S}.txt"
    await app.presenter.bot.send_document(
        cb.from_user.id,
        BufferedInputFile(report.encode("utf-8"), filename=name),
        caption="📤 <b>Diagnostic report</b>\nCredentials are redacted. You can share this file "
        "with a developer or coding assistant.",
    )


@router.callback_query(JobCB.filter())
async def on_job(cb: CallbackQuery, callback_data: JobCB, app: AppContext) -> None:
    a = callback_data.a
    if a == "export":
        await send_report(cb, app)
        return
    job = await app.repos.jobs.get(callback_data.id)
    if job is None:
        await safe_answer(cb, "This job no longer exists.", alert=True)
        return
    msg = msg_of(cb)
    tz = app.settings.current.tz

    if a == "view":
        await show_screen(cb, app, *screens.job_detail(job, tz))
        await safe_answer(cb)
    elif a in ("retry", "force"):
        if job.job_status not in (JobStatus.FAILED, JobStatus.DUPLICATE):
            await safe_answer(cb, "This job can't be retried right now.", alert=True)
            return
        # Point the job's progress messages at the message the button was pressed on.
        if msg is not None and msg.text is not None:
            await app.repos.jobs.update(
                job.id, status_message_id=msg.message_id, chat_id=msg.chat.id
            )
        else:
            sent = await app.presenter.bot.send_message(cb.from_user.id, job_status_text(job))
            await app.repos.jobs.update(
                job.id, status_message_id=sent.message_id, chat_id=sent.chat.id
            )
        ok = await app.downloads.retry(job.id, force=True if a == "force" else None)
        if not ok:
            await safe_answer(cb, "This job can't be retried right now.", alert=True)
            return
        fresh = await app.repos.jobs.require(job.id)
        if msg is not None and msg.text is not None:
            with contextlib.suppress(TelegramAPIError):
                await msg.edit_text(job_status_text(fresh))
        await safe_answer(cb, "🔁 Retrying…" if a == "retry" else "🔁 Downloading again…")
    elif a == "err":
        detail = job.error_detail or "(no technical details recorded)"
        text = (
            f"🔍 <b>Error details · job #{job.id}</b>\n"
            f"Code: <code>{esc(job.error_code or '?')}</code>\n"
            f"Message: {esc(job.error_message or '—')}\n"
            f"URL: {esc(job.url)}\n\n"
            f"<pre>{esc(detail[-3000:])}</pre>"
        )
        await app.presenter.bot.send_message(cb.from_user.id, text)
        await safe_answer(cb)
    elif a == "dismiss":
        await app.downloads.dismiss(job.id)
        if msg is not None:
            with contextlib.suppress(TelegramAPIError):
                await msg.delete()
        await safe_answer(cb, "Dismissed")
    else:
        await safe_answer(cb, "Unknown action.")
