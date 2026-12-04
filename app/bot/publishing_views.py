"""Telegram screens for Instagram publishing: confirmation, progress, results, connection."""

from __future__ import annotations

from zoneinfo import ZoneInfo

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.bot.callbacks import CTX_VIEW, Act, Nav, Pub
from app.bot.cards import HOME_BTN, PUB_LABELS, source_label
from app.database.models import MediaItem, Publication, PublicationStatus
from app.services.publishing import (
    AUTH_EXPIRED,
    NOT_CONFIGURED,
    ConnectionStatus,
    PublishPlan,
)
from app.utils.text import esc, fmt_resolution, fmt_size, truncate
from app.utils.timeutil import fmt_ago, fmt_local, from_iso

Screen = tuple[str, InlineKeyboardMarkup]
P = PublicationStatus

PROGRESS_STEPS = [P.PREPARING, P.UPLOADING, P.PROCESSING, P.PUBLISHING, P.PUBLISHED]
LOGIN_LABELS = {"facebook": "Facebook Login", "instagram": "Instagram Login"}


def _open_video(media_id: int, ctx: str = CTX_VIEW) -> InlineKeyboardButton:
    return InlineKeyboardButton(
        text="👁️ Open Video", callback_data=Act(a="view", id=media_id, c=ctx).pack()
    )


def publish_confirm(
    item: MediaItem, plan: PublishPlan, status: ConnectionStatus, ctx: str, login_type: str
) -> Screen:
    account = status.account_name or "⚠️ not verified yet"
    if plan.variant == "original":
        file_line = (
            f"Original file · {fmt_resolution(item.width, item.height)} · "
            f"{fmt_size(item.file_size)}"
        )
    else:
        file_line = f"Compressed preview · {fmt_size(item.preview_size)}"
    caption = item.caption.strip()
    shown = (
        f"<blockquote expandable>{esc(truncate(caption, 600))}</blockquote>"
        if caption
        else "<i>(no caption)</i>"
    )
    lines = [
        f"📲 <b>Publish video #{item.id} to Instagram?</b>",
        "",
        f"<b>Account:</b> {esc(account)} ({LOGIN_LABELS.get(login_type, login_type)})",
        f"<b>Connection:</b> {status.label}",
        f"<b>Source:</b> {source_label(item)}",
        f"<b>File:</b> {file_line}",
    ]
    for warning in plan.warnings + status.warnings:
        lines.append(f"<i>⚠️ {esc(warning)}</i>")
    lines += [
        "",
        f"<b>Final caption ({len(caption)} chars):</b>",
        shown,
        "",
        "This posts the video <b>publicly as a Reel</b> right away. "
        "Edit the caption first if needed.",
    ]
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(
            text="✅ Publish now", callback_data=Pub(a="go", id=item.id, c=ctx).pack()
        ),
        InlineKeyboardButton(
            text="✖️ Cancel", callback_data=Act(a="view", id=item.id, c=ctx).pack()
        ),
    )
    kb.row(
        InlineKeyboardButton(
            text="✏️ Edit Caption", callback_data=Act(a="cap", id=item.id, c=ctx).pack()
        )
    )
    return "\n".join(lines), kb.as_markup()


def progress_text(pub: Publication) -> str:
    current = pub.pub_status
    lines = [f"📲 <b>Publishing video #{pub.media_id} to Instagram</b>"]
    if pub.account_name:
        lines.append(f"Account: {esc(pub.account_name)}")
    lines.append("")
    reached = PROGRESS_STEPS.index(current) if current in PROGRESS_STEPS else -1
    for i, step in enumerate(PROGRESS_STEPS[:-1]):
        mark = "✅" if i < reached else ("▶️" if i == reached else "▫️")
        lines.append(f"{mark} {PUB_LABELS[step].split(' ', 1)[1]}")
    if current == P.PROCESSING and pub.container_status:
        lines.append(f"<i>Instagram status: {esc(pub.container_status)}</i>")
    lines += ["", "<i>You can keep using RepostKit; the result will be sent here.</i>"]
    return "\n".join(lines)


def result_view(pub: Publication, tz: ZoneInfo) -> Screen:
    kb = InlineKeyboardBuilder()
    status = pub.pub_status
    auto = " · 🤖 automatic" if pub.origin == "auto" else ""
    if status == P.PUBLISHED:
        when = fmt_local(from_iso(pub.published_at), tz) if pub.published_at else "just now"
        lines = [
            f"✅ <b>Published to Instagram</b> · video #{pub.media_id}{auto}",
            f"Account: {esc(pub.account_name or pub.account_id or '—')}",
            f"Published: {when}",
        ]
        if pub.permalink:
            lines.append(f"Link: {esc(pub.permalink)}")
            kb.row(InlineKeyboardButton(text="📲 View on Instagram", url=pub.permalink))
        else:
            lines.append("<i>Instagram confirmed the post; its link wasn't returned.</i>")
        lines.append("The video is now marked as published in your library.")
    elif status == P.UNCERTAIN:
        lines = [
            f"⚠️ <b>Publication status uncertain</b> · video #{pub.media_id}{auto}",
            "",
            esc(pub.error_message or "The outcome of the publish request is unknown."),
            "",
            "RepostKit did <b>not</b> retry. Check the status before publishing again — "
            "the video stays in your library and queue.",
        ]
        kb.row(
            InlineKeyboardButton(
                text="🔎 Check Status", callback_data=Pub(a="check", id=pub.id).pack()
            )
        )
    else:
        lines = [
            f"❌ <b>Publishing failed</b> · video #{pub.media_id}{auto}",
            f"Error: {esc(pub.error_message or 'Unknown error')}",
        ]
        if pub.error_code:
            code = pub.error_code + (f"/{pub.error_subcode}" if pub.error_subcode else "")
            lines.append(f"Code: <code>{esc(code)}</code>")
        lines.append("Your video is unchanged in the library/queue.")
        if pub.origin == "auto":
            lines.append(
                "<i>Automatic publications are retried on their own only when nothing could "
                "have been posted (network hiccups, rate limits); otherwise they wait for you "
                "in the queue.</i>"
            )
        kb.row(
            InlineKeyboardButton(text="🔁 Retry", callback_data=Pub(a="retry", id=pub.id).pack()),
            InlineKeyboardButton(
                text="🔍 Error Details", callback_data=Pub(a="err", id=pub.id).pack()
            ),
        )
    kb.row(_open_video(pub.media_id), HOME_BTN)
    return "\n".join(lines), kb.as_markup()


def publication_detail(pub: Publication, tz: ZoneInfo) -> Screen:
    if pub.pub_status in (P.PUBLISHED, P.FAILED, P.UNCERTAIN):
        text, kb = result_view(pub, tz)
        if pub.pub_status == P.UNCERTAIN and pub.container_status:
            text += f"\n\n<i>Last known Instagram status: {esc(pub.container_status)}</i>"
        return text, kb
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(text="🔄 Refresh", callback_data=Pub(a="view", id=pub.id).pack()),
        _open_video(pub.media_id),
    )
    return progress_text(pub), kb.as_markup()


def finish_confirm(pub: Publication) -> Screen:
    text = (
        f"📤 <b>Finish publishing video #{pub.media_id}?</b>\n\n"
        "Instagram reports that this upload is ready but <b>not published</b>. "
        "Finishing publishes this same upload — Instagram accepts each upload only once, "
        "so this cannot create a duplicate post."
    )
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(
            text="✅ Finish publishing", callback_data=Pub(a="finishyes", id=pub.id).pack()
        ),
        InlineKeyboardButton(text="✖️ Not now", callback_data=Pub(a="view", id=pub.id).pack()),
    )
    return text, kb.as_markup()


def error_details(pub: Publication) -> str:
    code = (pub.error_code or "—") + (f"/{pub.error_subcode}" if pub.error_subcode else "")
    return (
        f"🔍 <b>Publication #{pub.id} · video #{pub.media_id}</b>\n"
        f"Status: {esc(pub.status)}\n"
        f"Code: <code>{esc(code)}</code>\n"
        f"Message: {esc(pub.error_message or '—')}\n"
        f"Instagram upload status: {esc(pub.container_status or '—')}\n"
        f"Started: {esc(pub.created_at)} · finished: {esc(pub.finished_at or '—')}\n\n"
        f"<pre>{esc((pub.error_detail or '(no technical details)')[-2500:])}</pre>"
    )


def instagram_screen(
    status: ConnectionStatus,
    *,
    login_type: str | None,
    api_version: str | None,
    in_progress: int,
    uncertain: list[Publication],
    failed: list[Publication],
    failed_total: int,
    last: Publication | None,
    tz: ZoneInfo,
) -> Screen:
    lines = ["📲 <b>Instagram Publishing</b>", "", f"<b>Status:</b> {status.label}"]
    kb = InlineKeyboardBuilder()
    if status.state == NOT_CONFIGURED:
        lines += [
            esc(status.detail),
            "",
            "RepostKit can publish approved or queued videos as Instagram Reels through "
            "Meta's official API — only when you tap <b>📲 Publish to Instagram</b> and "
            "confirm. Scheduled times stay reminders.",
            "",
            "To enable it, add <code>INSTAGRAM_ACCESS_TOKEN</code> and "
            "<code>INSTAGRAM_USER_ID</code> to your .env file and restart. Step-by-step: "
            "<code>docs/INSTAGRAM_PUBLISHING.md</code>.",
        ]
        kb.row(HOME_BTN)
        return "\n".join(lines), kb.as_markup()
    lines.append(f"<b>Details:</b> {esc(status.detail)}")
    if status.account_name:
        lines.append(f"<b>Account:</b> {esc(status.account_name)}")
    lines.append(
        f"<b>Login type:</b> {LOGIN_LABELS.get(login_type or '', login_type)} · API {api_version}"
    )
    if status.checked_at:
        lines.append(f"<b>Last checked:</b> {fmt_ago(from_iso(status.checked_at))}")
    for warning in status.warnings:
        lines.append(f"⚠️ {esc(warning)}")
    if status.state == AUTH_EXPIRED:
        lines.append(
            "🔑 Create a new access token, put it in .env, restart RepostKit, then check "
            "the connection again."
        )
    lines += [
        "",
        f"⏳ In progress: {in_progress}",
        f"⚠️ Uncertain: {len(uncertain)}",
        f"❌ Failed: {failed_total}",
        "✅ Last publication: "
        + (fmt_local(from_iso(last.published_at), tz) if last and last.published_at else "none"),
        "",
        "<i>Tokens are never shown here, in logs or in diagnostic exports.</i>",
    ]
    for pub in uncertain[:3]:
        kb.row(
            InlineKeyboardButton(
                text=f"⚠️ Video #{pub.media_id} — check",
                callback_data=Pub(a="view", id=pub.id).pack(),
            )
        )
    for pub in failed[:3]:
        kb.row(
            InlineKeyboardButton(
                text=f"❌ Video #{pub.media_id} — {pub.error_code or 'failed'}",
                callback_data=Pub(a="view", id=pub.id).pack(),
            )
        )
    kb.row(
        InlineKeyboardButton(text="🔄 Check Connection", callback_data=Pub(a="conn").pack()),
        InlineKeyboardButton(text="🩺 Diagnostics", callback_data=Nav(to="diag").pack()),
    )
    kb.row(HOME_BTN)
    return "\n".join(lines), kb.as_markup()
