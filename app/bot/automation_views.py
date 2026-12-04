"""Classic-dashboard screens for publishing automation (V2.4).

Every screen is built from persisted state (settings + ``publish_schedules``), the same state
the Mini App uses, so both interfaces always agree.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.bot.callbacks import CTX_QUEUE, CTX_VIEW, Act, Auto, Pub
from app.bot.cards import HOME_BTN, creator_label, source_label
from app.database.models import MediaItem, PublishSchedule, ScheduleStatus
from app.services.automation import DISPLAY_LABELS, display_status, hold_text
from app.services.settings import (
    AUTOMATION_MODE_LABELS,
    MISSED_POLICY_LABELS,
    duration_label,
)
from app.utils.text import esc, truncate
from app.utils.timeutil import fmt_ago, fmt_local, utcnow

Screen = tuple[str, InlineKeyboardMarkup]
MODES = ("manual", "instant", "delayed")
STATE_LABELS = {
    "manual": "⚪ Manual Review",
    "active": "🟢 Active",
    "paused": "⏸️ Paused",
    "instagram_unavailable": "🔴 Instagram unavailable",
}
DISPLAY_ICONS = {
    "scheduled": "🤖",
    "paused": "⏸️",
    "publishing": "📤",
    "published": "✅",
    "failed": "❌",
    "attention": "⚠️",
    "reminder": "⏰",
    "manual": "📝",
}


def _b(text: str, a: str, id: int = 0, v: int = 0, c: str = CTX_VIEW) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=Auto(a=a, id=id, v=v, c=c).pack())


def countdown(when: datetime, now: datetime | None = None) -> str:
    seconds = int((when - (now or utcnow())).total_seconds())
    if seconds <= 0:
        return "due now" if seconds > -60 else f"overdue ({fmt_ago(when, now)})"
    minutes = (seconds + 59) // 60
    return f"in {duration_label(minutes)}"


def automation_screen(status: dict, settings, caption_desc: str, tz: ZoneInfo) -> Screen:  # type: ignore[no-untyped-def]
    s = settings
    mode = s.automation_mode
    account = status["account_name"] or (
        "connected" if status["instagram_configured"] else "not configured"
    )
    lines = [
        "🤖 <b>Publishing Automation</b>",
        "",
        f"Mode: <b>{AUTOMATION_MODE_LABELS[mode]}</b>",
        f"Status: <b>{STATE_LABELS[status['state']]}</b>",
        f"Instagram: <b>{esc(account)}</b>",
    ]
    if mode == "delayed":
        lines.append(f"Delay: <b>{duration_label(s.automation_delay_minutes)}</b> after processing")
    if mode != "manual":
        lines.append(f"Caption: <b>{esc(caption_desc)}</b>")
    lines += [
        f"Space out posts: <b>{duration_label(s.automation_interval_minutes)}</b>",
        f"Missed schedules: <b>{MISSED_POLICY_LABELS[s.automation_missed_policy]}</b>",
        f"Advance notice: <b>{duration_label(s.automation_upcoming_minutes)}</b>",
        "",
        f"📅 Scheduled: {status['scheduled']} · ⏸️ Paused: {status['paused_items']} · "
        f"⚠️ Attention: {status['attention']}",
    ]
    nxt = status.get("next")
    if nxt:
        from app.utils.timeutil import from_iso

        when = from_iso(nxt["at"])
        lines.append(f"Next: video #{nxt['media_id']} · {fmt_local(when, tz)} ({countdown(when)})")  # type: ignore[arg-type]
    if status["overdue"]:
        lines.append(f"⚠️ {status['overdue']} overdue publication(s)")
    lines += [
        "",
        "<i>Manual Review never publishes on its own. Automatic modes apply only to links you "
        "send after enabling them. RepostKit must stay running on your computer for "
        "scheduled posts to publish.</i>",
    ]
    kb = InlineKeyboardBuilder()
    kb.row(
        *[
            _b(("✓ " if m == mode else "") + label, "mode", v=i)
            for i, (m, label) in enumerate(
                zip(MODES, ("Manual", "Instant", "Delayed"), strict=True)
            )
        ]
    )
    if s.automation_paused:
        kb.row(_b("▶️ Resume Automatic Publishing", "resume"))
    else:
        kb.row(_b("⏸️ Pause Automatic Publishing", "pause"))
    if mode == "delayed":
        kb.row(_b("⏱️ Delay", "delay"), _b("↔️ Spacing", "intv"))
    else:
        kb.row(_b("↔️ Spacing", "intv"))
    if mode != "manual":
        kb.row(_b("✍️ Caption", "cap"), _b("🕳️ Missed", "miss"))
    else:
        kb.row(_b("🕳️ Missed", "miss"))
    kb.row(_b("🔔 Advance Notice", "lead"), _b(f"📅 Scheduled ({status['scheduled']})", "list"))
    kb.row(HOME_BTN)
    return "\n".join(lines), kb.as_markup()


def confirm_mode_screen(summary: dict) -> Screen:
    lines = [
        f"⚠️ <b>Enable {summary['mode_label']}?</b>",
        "",
        "Destination: <b>"
        + esc(summary["account_name"] or "your configured Instagram account")
        + "</b>",
        f"When: <b>{esc(summary['delay_label'])}</b>",
        f"Caption: <b>{esc(summary['caption_label'])}</b>",
        f"Spacing between posts: <b>{esc(summary['interval_label'])}</b>",
        "",
        "Videos from links you send <b>after</b> this will be published to Instagram "
        "<b>without further confirmation</b> (you can still edit, reschedule or cancel them in "
        "the queue before they publish). Existing library and queue items are not affected.",
        "",
        "Only send content you are authorized to redistribute.",
    ]
    v = MODES.index(summary["mode"])
    kb = InlineKeyboardBuilder()
    kb.row(_b("✅ Enable", "mode_ok", v=v), _b("✖️ Cancel", "menu"))
    return "\n".join(lines), kb.as_markup()


def manual_choice_screen(pending: int) -> Screen:
    text = (
        "↩️ <b>Switch to Manual Review</b>\n\n"
        f"{pending} video(s) are scheduled to publish automatically because of the current "
        "mode. What should happen to them?\n\n"
        "<i>Canceling keeps the videos, captions and favourites in your queue.</i>"
    )
    kb = InlineKeyboardBuilder()
    kb.row(_b("🛑 Cancel them (recommended)", "manual", v=0))
    kb.row(_b("📅 Keep their schedules", "manual", v=1))
    kb.row(_b("⬅️ Back", "menu"))
    return text, kb.as_markup()


def schedule_list_screen(
    rows: list[tuple[PublishSchedule, MediaItem]], tz: ZoneInfo, paused: bool
) -> Screen:
    lines = ["📅 <b>Automatic publications</b>", ""]
    kb = InlineKeyboardBuilder()
    if not rows:
        lines.append("Nothing is scheduled to publish automatically.")
    for sched, item in rows[:12]:
        key = display_status(sched, item, paused)
        lines.append(
            f"{DISPLAY_ICONS[key]} #{item.id} {esc(creator_label(item))} · "
            f"{fmt_local(sched.when, tz)} · {DISPLAY_LABELS[key]}"
        )
        kb.row(
            InlineKeyboardButton(
                text=f"{DISPLAY_ICONS[key]} #{item.id} · {fmt_local(sched.when, tz)}",
                callback_data=Act(a="view", id=item.id, c=CTX_QUEUE).pack(),
            )
        )
    if len(rows) > 12:
        lines.append(f"<i>…and {len(rows) - 12} more (see the Mini App queue).</i>")
    kb.row(_b("⬅️ Automation", "menu"), HOME_BTN)
    return "\n".join(lines), kb.as_markup()


def pick_time_screen(
    item: MediaItem, sched: PublishSchedule | None, tz: ZoneInfo, ctx: str
) -> Screen:
    lines = [
        f"🤖 <b>Automatically publish</b> · video #{item.id}",
        "",
        "Choose when RepostKit should publish this video to Instagram on its own.",
        f"Time zone: <code>{esc(tz.key)}</code>",
    ]
    if sched is not None:
        lines.append(f"Currently: {fmt_local(sched.when, tz)}")
    lines.append(
        "\n<i>This is different from ⏰ Schedule (a reminder only). You'll confirm first.</i>"
    )
    kb = InlineKeyboardBuilder()
    kb.row(_b("In 15 min", "at", item.id, 1, ctx), _b("In 1 hour", "at", item.id, 2, ctx))
    kb.row(_b("In 3 hours", "at", item.id, 3, ctx), _b("Next 8 PM", "at", item.id, 4, ctx))
    kb.row(_b("Tomorrow 9 AM", "at", item.id, 5, ctx), _b("Tomorrow 6 PM", "at", item.id, 6, ctx))
    kb.row(_b("✍️ Enter a Time", "custom", item.id, 0, ctx))
    kb.row(
        InlineKeyboardButton(text="⬅️ Back", callback_data=Act(a="view", id=item.id, c=ctx).pack())
    )
    return "\n".join(lines), kb.as_markup()


def confirm_schedule_screen(
    item: MediaItem, when: datetime, account: str | None, tz: ZoneInfo, ctx: str
) -> Screen:
    caption = item.caption.strip()
    lines = [
        "🤖 <b>Confirm automatic publication</b>",
        "",
        f"Video: #{item.id} · {source_label(item)} · {esc(creator_label(item))}",
        f"Destination: <b>{esc(account or 'your configured Instagram account')}</b>",
        f"Publishes: <b>{fmt_local(when, tz, with_year=True)}</b> ({countdown(when)})",
        "",
        "<b>Caption:</b>",
        f"<blockquote expandable>{esc(truncate(caption, 700))}</blockquote>"
        if caption
        else "<i>(no caption)</i>",
        "",
        "It will publish without asking again. You can edit the caption, reschedule or cancel "
        "it from the queue until publishing starts.",
    ]
    minutes = int(when.timestamp() // 60)
    kb = InlineKeyboardBuilder()
    kb.row(_b("✅ Schedule Publication", "ok", item.id, minutes, ctx))
    kb.row(
        _b("⬅️ Other Time", "pick", item.id, 0, ctx),
        InlineKeyboardButton(
            text="✖️ Cancel", callback_data=Act(a="view", id=item.id, c=ctx).pack()
        ),
    )
    return "\n".join(lines), kb.as_markup()


def schedule_rows(
    kb: InlineKeyboardBuilder, item: MediaItem, sched: PublishSchedule | None, ctx: str
) -> None:
    """Rows added to a media card for its automatic schedule (classic dashboard)."""
    if sched is None or not sched.is_open:
        kb.row(_b("🤖 Auto-Publish…", "pick", item.id, 0, ctx))
        return
    st = sched.sched_status
    if st in (ScheduleStatus.CLAIMED, ScheduleStatus.PUBLISHING, ScheduleStatus.UNCERTAIN):
        return  # the publication row above already shows progress / Check Status
    row = [_b("🤖 Change Time", "pick", item.id, 0, ctx)]
    if st == ScheduleStatus.SCHEDULED:
        row.append(_b("⏸️ Pause", "ipause", item.id, 0, ctx))
    elif st == ScheduleStatus.PAUSED:
        row.append(_b("▶️ Resume", "iresume", item.id, 0, ctx))
    kb.row(*row)
    kb.row(
        _b("🛑 Cancel Auto-Publish", "x", item.id, 0, ctx),
        _b("📝 Back to Review", "review", item.id, 0, ctx),
    )


def schedule_line(sched: PublishSchedule | None, tz: ZoneInfo, paused: bool) -> str | None:
    if sched is None or not sched.is_open:
        return None
    key = display_status(sched, None, paused)
    text = f"{DISPLAY_ICONS[key]} {DISPLAY_LABELS[key]}"
    if key in ("scheduled", "paused"):
        text += f" · {fmt_local(sched.when, tz)} ({countdown(sched.when)})"
    if key in ("attention", "failed"):
        text += f" — {esc(hold_text(sched))}"
    return text


def upcoming_text(item: MediaItem, sched: PublishSchedule, tz: ZoneInfo) -> str:
    return (
        f"🤖 <b>Publishing soon</b> · video #{item.id}\n"
        f"Your {source_label(item)} video by {esc(creator_label(item))} is scheduled to publish "
        f"to Instagram {countdown(sched.when)} ({fmt_local(sched.when, tz)}).\n"
        "You can still edit the caption, reschedule or cancel it."
    )


def scheduled_text(item: MediaItem, sched: PublishSchedule, tz: ZoneInfo) -> str:
    return (
        f"🤖 <b>Automatic publication scheduled</b> · video #{item.id}\n"
        f"{source_label(item)} · {esc(creator_label(item))}\n"
        f"Publishes: {fmt_local(sched.when, tz)} ({countdown(sched.when)})\n"
        f"Caption: {esc(sched.caption_source or 'video caption')}"
    )


def attention_text(item: MediaItem, sched: PublishSchedule, reason: str, tz: ZoneInfo) -> str:
    verb = "canceled" if sched.sched_status == ScheduleStatus.CANCELED else "needs attention"
    return (
        f"⚠️ <b>Automatic publication {verb}</b> · video #{item.id}\n"
        f"{esc(reason)}\n"
        f"Planned for: {fmt_local(sched.when, tz)}\n"
        "Nothing was published. The video and caption are kept in your queue."
    )


def per_item_keyboard(item: MediaItem, sched: PublishSchedule) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(
            text="👁️ View", callback_data=Act(a="view", id=item.id, c=CTX_QUEUE).pack()
        ),
        InlineKeyboardButton(
            text="✏️ Edit Caption", callback_data=Act(a="cap", id=item.id, c=CTX_QUEUE).pack()
        ),
    )
    if sched.sched_status in (ScheduleStatus.SCHEDULED, ScheduleStatus.PAUSED, ScheduleStatus.HELD):
        kb.row(
            _b("⏰ Reschedule", "pick", item.id, 0, CTX_QUEUE),
            _b("🛑 Cancel", "x", item.id, 0, CTX_QUEUE),
        )
    if sched.sched_status == ScheduleStatus.HELD:
        kb.row(
            InlineKeyboardButton(
                text="📲 Publish Now", callback_data=Pub(a="ask", id=item.id, c=CTX_QUEUE).pack()
            )
        )
    return kb.as_markup()
