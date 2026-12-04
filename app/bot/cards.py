"""Media cards and job status messages: formatting + keyboards."""

from __future__ import annotations

from zoneinfo import ZoneInfo

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.bot.callbacks import (
    CTX_HISTORY,
    CTX_LIBRARY,
    CTX_QUEUE,
    CTX_REVIEW,
    Act,
    Apply,
    HPage,
    JobCB,
    Nav,
    Pub,
    QPage,
    Rev,
    Sched,
    XMore,
)
from app.database.models import (
    CaptionPreset,
    HashtagGroup,
    Job,
    JobStatus,
    MediaItem,
    MediaStatus,
    Publication,
    PublicationStatus,
    PublishSchedule,
)
from app.downloaders import PLATFORM_EMOJI, creator_handle, platform_name
from app.services.captions import VARIABLES
from app.utils.text import (
    esc,
    fmt_duration,
    fmt_resolution,
    fmt_size,
    progress_bar,
    truncate,
    visible_len,
)
from app.utils.timeutil import fmt_date, fmt_local, from_iso

CAPTION_LIMIT = 1000  # Telegram allows 1024 visible characters for media captions

STATUS_LABELS = {
    MediaStatus.PENDING_REVIEW: "🕓 Pending review",
    MediaStatus.APPROVED: "✅ Approved",
    MediaStatus.QUEUED: "📅 Queued",
    MediaStatus.MARKED_PUBLISHED: "📤 Marked as published",
    MediaStatus.REJECTED: "🚫 Rejected",
    MediaStatus.DISCARDED: "🗑️ Discarded",
}

JOB_LABELS = {
    JobStatus.RECEIVED: "⏳ Queued",
    JobStatus.RETRIEVING: "🔎 Retrieving video…",
    JobStatus.DOWNLOADING: "⬇️ Downloading…",
    JobStatus.PROCESSING: "⚙️ Processing media…",
    JobStatus.PREVIEWING: "🖼️ Preparing preview…",
    JobStatus.DONE: "✅ Ready",
    JobStatus.FAILED: "❌ Failed",
    JobStatus.DUPLICATE: "♻️ Duplicate",
    JobStatus.DISMISSED: "✖️ Dismissed",
}

HOME_BTN = InlineKeyboardButton(text="🏠 Dashboard", callback_data=Nav(to="home").pack())


def source_label(item: MediaItem) -> str:
    return f"{PLATFORM_EMOJI.get(item.platform, '🎬')} {platform_name(item.platform)}"


def creator_label(item: MediaItem) -> str:
    return creator_handle(item.platform, item.creator) or "unknown"


def status_line(item: MediaItem, pub: Publication | None = None) -> str:
    if (
        item.media_status == MediaStatus.MARKED_PUBLISHED
        and pub is not None
        and pub.pub_status == PublicationStatus.PUBLISHED
    ):
        label = "📲 Published to Instagram"
        if item.is_saved:
            label += " · ⭐ Saved"
        return label
    label = STATUS_LABELS[item.media_status]
    if item.is_saved and item.media_status != MediaStatus.DISCARDED:
        label += " · ⭐ Saved"
    return label


def short_line(item: MediaItem) -> str:
    """One-line summary used in lists."""
    star = " ⭐" if item.is_saved else ""
    return (
        f"{PLATFORM_EMOJI.get(item.platform, '🎬')} {esc(creator_label(item))} · "
        f"{fmt_duration(item.duration)} · {STATUS_LABELS[item.media_status]}{star}"
    )


def card_text(
    item: MediaItem,
    *,
    tz: ZoneInfo,
    upload_limit: int,
    header: str | None = None,
    note: str | None = None,
    limit: int = CAPTION_LIMIT,
    pub: Publication | None = None,
    auto_line: str | None = None,
) -> str:
    head = header or f"🎬 <b>Video #{item.id}</b>"
    lines = [head]
    if note:
        lines.append(f"<i>{note}</i>")
    lines.append("")
    lines.append(f"<b>Source:</b> {source_label(item)}")
    lines.append(f"<b>Creator:</b> {esc(creator_label(item))}")
    if item.community:  # e.g. the subreddit (V2.2)
        lines.append(f"<b>Community:</b> {esc(item.community)}")
    lines.append(
        f"<b>Duration:</b> {fmt_duration(item.duration)} · "
        f"<b>Resolution:</b> {fmt_resolution(item.width, item.height)}"
    )
    lines.append(f"<b>File size:</b> {fmt_size(item.file_size)}")
    lines.append(f"<b>Status:</b> {status_line(item, pub)}")
    if item.media_status == MediaStatus.QUEUED:
        when = f"⏰ {fmt_local(item.scheduled, tz)}" if item.scheduled_at else "no planned time"
        lines.append(f"<b>Queue:</b> #{item.queue_position} · {when}")
    if auto_line:
        lines.append(f"<b>Auto-publish:</b> {auto_line}")
    ig = publication_line(pub, tz)
    if ig:
        lines.append(f"<b>Instagram:</b> {ig}")
    if item.media_count and item.media_count > 1:
        lines.append(f"<i>ℹ️ The source post contains {item.media_count} videos.</i>")
    if item.files_deleted:
        lines.append("<i>Files have been deleted from storage.</i>")
    elif item.preview_path:
        if item.preview_size is not None and item.preview_size < item.file_size:
            kind = f"a compressed preview ({fmt_size(item.preview_size)})"
        else:  # converted for compatibility (e.g. from HEVC/VP9), not to save space
            kind = f"an H.264 copy made for compatibility ({fmt_size(item.preview_size)})"
        lines.append(
            f"<i>ℹ️ Showing {kind}. The original ({fmt_size(item.file_size)}) is stored locally.</i>"
        )
    elif item.preview_note:
        lines.append(
            f"<i>⚠️ No preview available: {esc(item.preview_note)} "
            "The original is stored locally.</i>"
        )
    elif item.file_size and item.file_size > upload_limit:
        lines.append("<i>ℹ️ Original exceeds Telegram's upload limit.</i>")

    label = "Suggested caption" if item.media_status == MediaStatus.PENDING_REVIEW else "Caption"
    body = "\n".join(lines)
    caption = item.caption or ""
    if not caption.strip():
        return f"{body}\n\n<b>{label}:</b> <i>(none)</i>"
    budget = limit - visible_len(body) - len(label) - 10
    if budget < 40:
        return f"{body}\n\n<b>{label}:</b> <i>tap 📋 Get Caption</i>"
    shown = truncate(caption, budget)
    return f"{body}\n\n<b>{label}:</b>\n<blockquote expandable>{esc(shown)}</blockquote>"


def _file_row(kb: InlineKeyboardBuilder, item: MediaItem, ctx: str) -> None:
    if item.is_saved:
        kb.row(
            InlineKeyboardButton(
                text="📥 Retrieve", callback_data=Act(a="get", id=item.id, c=ctx).pack()
            ),
            InlineKeyboardButton(
                text="☆ Unsave", callback_data=Act(a="unsave", id=item.id, c=ctx).pack()
            ),
        )
    else:
        kb.row(
            InlineKeyboardButton(
                text="📥 Save Video", callback_data=Act(a="save", id=item.id, c=ctx).pack()
            )
        )


def _btn(text: str, action: str, item: MediaItem, ctx: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=Act(a=action, id=item.id, c=ctx).pack())


def _source_btn(item: MediaItem) -> InlineKeyboardButton:
    return InlineKeyboardButton(text="🔗 Original Source", url=item.canonical_url)


PUB_LABELS = {
    PublicationStatus.PREPARING: "⏳ Preparing",
    PublicationStatus.UPLOADING: "⬆️ Uploading",
    PublicationStatus.PROCESSING: "⚙️ Processing on Instagram",
    PublicationStatus.PUBLISHING: "📤 Publishing",
    PublicationStatus.PUBLISHED: "✅ Published",
    PublicationStatus.FAILED: "❌ Failed",
    PublicationStatus.UNCERTAIN: "⚠️ Publication status uncertain",
}


def publication_line(pub: Publication | None, tz: ZoneInfo) -> str | None:
    if pub is None:
        return None
    status = pub.pub_status
    if status == PublicationStatus.PUBLISHED:
        when = fmt_local(from_iso(pub.published_at), tz) if pub.published_at else ""
        return f"✅ published {when}".rstrip()
    return PUB_LABELS[status]


def _publish_rows(
    kb: InlineKeyboardBuilder, item: MediaItem, ctx: str, ig: bool, pub: Publication | None
) -> None:
    if pub is not None and pub.is_open:
        label = (
            "⚠️ Publication uncertain — Check"
            if pub.pub_status == PublicationStatus.UNCERTAIN
            else f"{PUB_LABELS[pub.pub_status]}… · View"
        )
        kb.row(InlineKeyboardButton(text=label, callback_data=Pub(a="view", id=pub.id).pack()))
        return
    if pub is not None and pub.pub_status == PublicationStatus.PUBLISHED:
        if pub.permalink:
            kb.row(InlineKeyboardButton(text="📲 View on Instagram", url=pub.permalink))
        return
    if ig and item.media_status in (MediaStatus.APPROVED, MediaStatus.QUEUED):
        kb.row(
            InlineKeyboardButton(
                text="📲 Publish to Instagram",
                callback_data=Pub(a="ask", id=item.id, c=ctx).pack(),
            )
        )


def _more_videos_row(kb: InlineKeyboardBuilder, item: MediaItem) -> None:
    if item.platform != "x" or not item.media_count or item.media_count < 2:
        return
    if item.source_id and "/" in item.source_id:
        return  # this item is itself one of the "other" videos
    kb.row(
        *[
            InlineKeyboardButton(
                text=f"➕ Video {n}/{item.media_count}",
                callback_data=XMore(id=item.id, n=n).pack(),
            )
            for n in range(2, min(item.media_count, 4) + 1)
        ]
    )


def card_keyboard(
    item: MediaItem,
    ctx: str,
    review: tuple[int, int] | None = None,
    *,
    ig: bool = False,
    pub: Publication | None = None,
    sched: PublishSchedule | None = None,
) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    s = item.media_status
    _publish_rows(kb, item, ctx, ig, pub)
    if (
        ig
        and s in (MediaStatus.APPROVED, MediaStatus.QUEUED)
        and not (pub and (pub.is_open or pub.pub_status == PublicationStatus.PUBLISHED))
    ):
        from app.bot.automation_views import schedule_rows

        schedule_rows(kb, item, sched, ctx)
    if s == MediaStatus.PENDING_REVIEW:
        kb.row(
            _btn("✅ Approve", "approve", item, ctx), _btn("📅 Add to Queue", "queue", item, ctx)
        )
        kb.row(
            _btn("✏️ Edit Caption", "cap", item, ctx), _btn("📋 Get Caption", "getcap", item, ctx)
        )
        _file_row(kb, item, ctx)
        kb.row(_btn("🚫 Reject", "reject", item, ctx), _btn("🗑️ Discard", "discard", item, ctx))
        kb.row(_source_btn(item))
    elif s == MediaStatus.APPROVED:
        kb.row(
            _btn("📅 Add to Queue", "queue", item, ctx), _btn("✏️ Edit Caption", "cap", item, ctx)
        )
        kb.row(
            _btn("📋 Get Caption", "getcap", item, ctx),
            _btn("📤 Mark as Published", "pub", item, ctx),
        )
        _file_row(kb, item, ctx)
        kb.row(_source_btn(item), _btn("🗑️ Discard", "discard", item, ctx))
    elif s == MediaStatus.QUEUED:
        kb.row(_btn("⏰ Schedule", "sched", item, ctx), _btn("✏️ Edit Caption", "cap", item, ctx))
        kb.row(
            _btn("📋 Get Caption", "getcap", item, ctx),
            _btn("📤 Mark as Published", "pub", item, ctx),
        )
        _file_row(kb, item, ctx)
        if ctx == CTX_QUEUE:
            kb.row(_btn("⬆️ Move Up", "up", item, ctx), _btn("⬇️ Move Down", "down", item, ctx))
        kb.row(
            _btn("↩️ Back to Library", "unqueue", item, ctx), _btn("🗑️ Discard", "discard", item, ctx)
        )
        kb.row(_source_btn(item))
    elif s == MediaStatus.MARKED_PUBLISHED:
        kb.row(
            _btn("📋 Get Caption", "getcap", item, ctx),
            _btn("↩️ Undo Published", "unpub", item, ctx),
        )
        _file_row(kb, item, ctx)
        kb.row(_source_btn(item), _btn("🗑️ Discard", "discard", item, ctx))
    elif s == MediaStatus.REJECTED:
        kb.row(
            _btn("↩️ Restore to Review", "restore", item, ctx),
            _btn("🗑️ Discard", "discard", item, ctx),
        )
        kb.row(_source_btn(item))
    else:  # DISCARDED
        kb.row(_source_btn(item))

    if s != MediaStatus.DISCARDED:
        _more_videos_row(kb, item)
    _nav_rows(kb, ctx, review)
    return kb.as_markup()


def _nav_rows(kb: InlineKeyboardBuilder, ctx: str, review: tuple[int, int] | None = None) -> None:
    if ctx == CTX_REVIEW and review is not None:
        idx, total = review
        kb.row(
            InlineKeyboardButton(text="◀️ Previous", callback_data=Rev(i=max(idx - 1, 0)).pack()),
            InlineKeyboardButton(text=f"{idx + 1}/{total}", callback_data=Nav(to="noop").pack()),
            InlineKeyboardButton(text="Next ▶️", callback_data=Rev(i=idx + 1).pack()),
        )
        kb.row(HOME_BTN)
    elif ctx == CTX_LIBRARY:
        kb.row(
            InlineKeyboardButton(text="⬅️ Library", callback_data=Nav(to="libback").pack()), HOME_BTN
        )
    elif ctx == CTX_QUEUE:
        kb.row(InlineKeyboardButton(text="⬅️ Queue", callback_data=QPage(pg=0).pack()), HOME_BTN)
    elif ctx == CTX_HISTORY:
        kb.row(InlineKeyboardButton(text="⬅️ History", callback_data=HPage(pg=0).pack()), HOME_BTN)
    else:
        kb.row(HOME_BTN)


def back_to_card(item: MediaItem, ctx: str, text: str = "⬅️ Back") -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=Act(a="view", id=item.id, c=ctx).pack())


def discard_confirm(item: MediaItem, ctx: str) -> tuple[str, InlineKeyboardMarkup]:
    extra = ""
    if item.media_status == MediaStatus.QUEUED:
        extra = (
            f"\nIt is in the posting queue (#{item.queue_position}) and will be removed from it."
        )
    if item.is_saved:
        extra += "\nIt is marked ⭐ Saved."
    text = (
        f"🗑️ <b>Discard video #{item.id}?</b>\n\n"
        f"{source_label(item)} · {esc(creator_label(item))}{extra}\n\n"
        "The downloaded files will be <b>deleted</b> from storage. "
        "The record is kept so the link is recognised later."
    )
    kb = InlineKeyboardBuilder()
    kb.row(
        _btn("🗑️ Yes, discard", "discard_yes", item, ctx),
        back_to_card(item, ctx, "✖️ Cancel"),
    )
    return text, kb.as_markup()


def caption_editor(item: MediaItem, ctx: str) -> tuple[str, InlineKeyboardMarkup]:
    current = item.caption.strip()
    shown = (
        f"<blockquote expandable>{esc(truncate(current, 700))}</blockquote>"
        if current
        else "<i>(no caption)</i>"
    )
    variables = " ".join(f"<code>{{{v}}}</code>" for v in VARIABLES)
    text = (
        f"✏️ <b>Edit caption</b> · video #{item.id}\n\n<b>Current caption:</b>\n{shown}\n\n"
        f"Write your own (variables: {variables}), apply a preset, or add a hashtag group."
    )
    kb = InlineKeyboardBuilder()
    kb.row(_btn("✍️ Write New", "cw", item, ctx), _btn("📋 Use Preset", "cp", item, ctx))
    kb.row(_btn("#️⃣ Add Hashtags", "ct", item, ctx), _btn("📄 Original Caption", "co", item, ctx))
    kb.row(_btn("🧹 Clear", "cc", item, ctx), back_to_card(item, ctx, "✅ Done"))
    return text, kb.as_markup()


def preset_picker(
    item: MediaItem, ctx: str, presets: list[CaptionPreset]
) -> tuple[str, InlineKeyboardMarkup]:
    kb = InlineKeyboardBuilder()
    for p in presets[:20]:
        kb.row(
            InlineKeyboardButton(
                text=f"📝 {p.name}", callback_data=Apply(k="p", pid=p.id, id=item.id, c=ctx).pack()
            )
        )
    kb.row(_btn("⬅️ Back", "cap", item, ctx))
    text = (
        f"📋 <b>Choose a caption preset</b> for video #{item.id}"
        if presets
        else "📋 <b>No caption presets yet.</b>\nCreate one in Dashboard → Caption Presets."
    )
    return text, kb.as_markup()


def hashtag_picker(
    item: MediaItem, ctx: str, groups: list[HashtagGroup]
) -> tuple[str, InlineKeyboardMarkup]:
    kb = InlineKeyboardBuilder()
    for g in groups[:20]:
        kb.row(
            InlineKeyboardButton(
                text=f"#️⃣ {g.name}", callback_data=Apply(k="h", pid=g.id, id=item.id, c=ctx).pack()
            )
        )
    kb.row(_btn("⬅️ Back", "cap", item, ctx))
    text = (
        f"#️⃣ <b>Add a hashtag group</b> to video #{item.id}"
        if groups
        else "#️⃣ <b>No hashtag groups yet.</b>\nCreate one in Dashboard → Caption Presets."
    )
    return text, kb.as_markup()


def schedule_menu(
    item: MediaItem, ctx: str, tz: ZoneInfo, header: str | None = None
) -> tuple[str, InlineKeyboardMarkup]:
    current = fmt_local(item.scheduled, tz) if item.scheduled_at else "none"
    text = (
        f"{header + chr(10) + chr(10) if header else ''}"
        f"⏰ <b>Plan a posting time</b> · video #{item.id}\n"
        f"Current: {current}\nTime zone: <code>{esc(tz.key)}</code>\n\n"
        "RepostKit will send you a reminder with the video and caption. A reminder never "
        "publishes anything — use 🤖 Auto-Publish for that."
    )

    def b(label: str, opt: str) -> InlineKeyboardButton:
        return InlineKeyboardButton(
            text=label, callback_data=Sched(o=opt, id=item.id, c=ctx).pack()
        )

    kb = InlineKeyboardBuilder()
    kb.row(b("In 1 hour", "1h"), b("In 3 hours", "3h"))
    kb.row(b("Next 8 PM", "n20"), b("Tomorrow 9 AM", "t9"))
    kb.row(b("Tomorrow 12 PM", "t12"), b("Tomorrow 6 PM", "t18"))
    kb.row(b("✍️ Enter a Time", "custom"))
    kb.row(b("🚫 No Time", "clear"), back_to_card(item, ctx, "⬅️ Back"))
    return text, kb.as_markup()


# ---- job status messages --------------------------------------------------------------


def job_status_text(job: Job, progress: float | None = None) -> str:
    status = job.job_status
    lines = [
        "📥 <b>Link received</b>",
        f"Platform: {platform_name(job.platform)}",
        f"Status: {JOB_LABELS.get(status, status.value)}"
        + (f" {round(progress * 100)}%" if progress is not None else ""),
    ]
    if progress is not None:
        lines.append(progress_bar(progress))
    if status == JobStatus.RECEIVED and job.error_message:
        lines.append(f"<i>⚠️ {esc(job.error_message)}</i>")
    return "\n".join(lines)


def job_failed_view(job: Job) -> tuple[str, InlineKeyboardMarkup]:
    text = (
        "❌ <b>Download failed</b>\n"
        f"Platform: {platform_name(job.platform)}\n"
        f"Error: {esc(job.error_message or 'Unknown error')}\n\n"
        "Your URL has been retained. You can retry this job later."
    )
    return text, job_failed_keyboard(job)


def job_failed_keyboard(job: Job, back: bool = False) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(text="🔁 Retry", callback_data=JobCB(a="retry", id=job.id).pack()),
        InlineKeyboardButton(text="🔍 View Error", callback_data=JobCB(a="err", id=job.id).pack()),
    )
    kb.row(
        InlineKeyboardButton(
            text="📤 Export Diagnostics", callback_data=JobCB(a="export", id=job.id).pack()
        ),
        InlineKeyboardButton(text="✖️ Dismiss", callback_data=JobCB(a="dismiss", id=job.id).pack()),
    )
    if back:
        kb.row(InlineKeyboardButton(text="⬅️ Failed Jobs", callback_data=Nav(to="failed").pack()))
    return kb.as_markup()


def duplicate_view(
    job: Job, existing: MediaItem | None, tz: ZoneInfo
) -> tuple[str, InlineKeyboardMarkup]:
    kb = InlineKeyboardBuilder()
    if existing is None:
        note = esc(job.error_message or "being processed")
        text = f"⏳ <b>Already in progress</b>\nThis link is {note}."
        kb.row(
            InlineKeyboardButton(
                text="✖️ Dismiss", callback_data=JobCB(a="dismiss", id=job.id).pack()
            )
        )
        return text, kb.as_markup()
    text = (
        "♻️ <b>Video already exists</b>\n"
        f"This video was previously collected on {fmt_date(from_iso(existing.created_at), tz)}.\n"
        f"Current status: {status_line(existing)}"
    )
    kb.row(
        InlineKeyboardButton(
            text="👁️ View Existing", callback_data=Act(a="view", id=existing.id).pack()
        ),
        InlineKeyboardButton(
            text="📥 Retrieve Video", callback_data=Act(a="get", id=existing.id).pack()
        ),
    )
    kb.row(
        InlineKeyboardButton(
            text="🔁 Download Again", callback_data=JobCB(a="force", id=job.id).pack()
        ),
        InlineKeyboardButton(text="✖️ Cancel", callback_data=JobCB(a="dismiss", id=job.id).pack()),
    )
    return text, kb.as_markup()


def reminder_text(item: MediaItem, tz: ZoneInfo, ig: bool = False) -> str:
    action = (
        "Tap <b>📲 Publish to Instagram</b> to post it now (you'll confirm first), or post "
        "it yourself and tap <b>Mark as Published</b>."
        if ig
        else "RepostKit does not post for you — publish it in Instagram, then tap "
        "<b>Mark as Published</b>."
    )
    return (
        "⏰ <b>Your next post is ready</b>\n"
        f"Scheduled time: {fmt_local(item.scheduled, tz)}\n"
        f"Source: {source_label(item)} · {esc(creator_label(item))}\n\n"
        "Your video and caption are prepared. Reminders never publish automatically. "
        f"{action}"
    )


def reminder_keyboard(
    item: MediaItem, ig: bool = False, pub: Publication | None = None
) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    _publish_rows(kb, item, CTX_QUEUE, ig, pub)
    kb.row(
        _btn("📥 Retrieve Video", "get", item, CTX_QUEUE),
        _btn("📋 Get Caption", "getcap", item, CTX_QUEUE),
    )
    kb.row(_btn("✅ Mark as Published", "pub", item, CTX_QUEUE))
    kb.row(_btn("⏰ Reschedule", "sched", item, CTX_QUEUE), _btn("⏭️ Skip", "skip", item, CTX_QUEUE))
    return kb.as_markup()
