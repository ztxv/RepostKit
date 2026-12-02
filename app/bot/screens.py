"""Text screens. Each returns ``(html_text, keyboard)`` built from real persisted state."""

from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app import APP_NAME, TAGLINE
from app.bot.callbacks import (
    CTX_HISTORY,
    CTX_LIBRARY,
    CTX_QUEUE,
    Act,
    Cap,
    FPage,
    HPage,
    JobCB,
    Lib,
    Nav,
    QPage,
    Set,
    Stor,
    Tz,
)
from app.bot.cards import HOME_BTN, short_line
from app.context import AppContext
from app.database.models import ACTIVE_JOB_STATUSES, CaptionPreset, HashtagGroup, Job, JobStatus
from app.database.repositories import ACTIVE_LIBRARY_STATUSES
from app.downloaders import PLATFORM_NAMES, platform_name
from app.services.captions import CaptionContext, render_template
from app.services.diagnostics import ICONS
from app.services.settings import (
    CAPTION_MODE_LABELS,
    PREVIEW_LABELS,
    QUALITY_LABELS,
    retention_label,
)
from app.services.storage import RETENTION_ELIGIBLE
from app.utils.text import esc, fmt_size, truncate
from app.utils.timeutil import fmt_local, from_iso

Screen = tuple[str, InlineKeyboardMarkup]
PAGE_SIZE = 8

COMMON_TIMEZONES = [
    "UTC",
    "Europe/London",
    "Europe/Berlin",
    "America/New_York",
    "America/Chicago",
    "America/Los_Angeles",
    "Asia/Dubai",
    "Asia/Karachi",
    "Asia/Kolkata",
    "Asia/Singapore",
    "Australia/Sydney",
]

LIB_STATUS_FILTERS: dict[str, tuple[str, list[str] | None, bool | None]] = {
    # key: (label, statuses, saved)
    "active": ("All active", [s.value for s in ACTIVE_LIBRARY_STATUSES], None),
    "pending": ("Pending review", ["PENDING_REVIEW"], None),
    "approved": ("Approved", ["APPROVED"], None),
    "queued": ("Queued", ["QUEUED"], None),
    "saved": ("⭐ Saved", None, True),
    "published": ("Published", ["MARKED_PUBLISHED"], None),
    "rejected": ("Rejected", ["REJECTED"], None),
    "discarded": ("Discarded", ["DISCARDED"], None),
}
LIB_PLATFORMS = ["all", *PLATFORM_NAMES.keys()]


def _pager(
    kb: InlineKeyboardBuilder,
    page: int,
    pages: int,
    make: callable,  # type: ignore[valid-type]
) -> None:
    if pages <= 1:
        return
    kb.row(
        InlineKeyboardButton(text="◀️", callback_data=make(max(page - 1, 0))),
        InlineKeyboardButton(text=f"{page + 1}/{pages}", callback_data=Nav(to="noop").pack()),
        InlineKeyboardButton(text="▶️", callback_data=make(min(page + 1, pages - 1))),
    )


def _pages(total: int) -> int:
    return max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)


# ---- dashboard ---------------------------------------------------------------------------


async def dashboard(app: AppContext) -> Screen:
    counts = await app.repos.media.counts_by_status()
    saved = await app.repos.media.count_saved()
    failed = await app.repos.jobs.count_by_status([JobStatus.FAILED.value])
    active = await app.repos.jobs.count_by_status([s.value for s in ACTIVE_JOB_STATUSES])
    usage = app.storage.usage()
    degraded = not app.media_tools.can_transcode or not app.media_tools.can_probe
    system = "🟡 Online (FFmpeg missing — see Diagnostics)" if degraded else "🟢 Online"
    lines = [
        f"<b>{APP_NAME}</b>",
        f"<i>{TAGLINE}</i>",
        "",
        f"System: {system}",
    ]
    if active:
        lines.append(f"⏳ Processing: {active}")
    lines += [
        f"🕓 Pending review: {counts['PENDING_REVIEW']}",
        f"📅 Queued videos: {counts['QUEUED']}",
        f"⭐ Saved videos: {saved}",
        f"📤 Manually marked as published: {counts['MARKED_PUBLISHED']}",
        f"⚠️ Failed jobs: {failed}",
        f"💾 Storage used: {fmt_size(usage.media_total)}",
        "",
        "<i>Share or paste a TikTok / Instagram link to collect a video.</i>",
    ]
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(
            text=f"🕓 Review Videos ({counts['PENDING_REVIEW']})",
            callback_data=Nav(to="review").pack(),
        ),
        InlineKeyboardButton(
            text=f"📅 Posting Queue ({counts['QUEUED']})", callback_data=Nav(to="queue").pack()
        ),
    )
    kb.row(
        InlineKeyboardButton(text="📚 Media Library", callback_data=Nav(to="library").pack()),
        InlineKeyboardButton(text="🕘 History", callback_data=Nav(to="history").pack()),
    )
    kb.row(
        InlineKeyboardButton(text="✍️ Caption Presets", callback_data=Nav(to="captions").pack()),
        InlineKeyboardButton(text="⚙️ Settings", callback_data=Nav(to="settings").pack()),
    )
    kb.row(
        InlineKeyboardButton(text="🩺 Diagnostics", callback_data=Nav(to="diag").pack()),
        InlineKeyboardButton(text="❓ Help", callback_data=Nav(to="help").pack()),
    )
    return "\n".join(lines), kb.as_markup()


def review_empty() -> Screen:
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="📚 Media Library", callback_data=Nav(to="library").pack()))
    kb.row(HOME_BTN)
    return (
        "🎉 <b>Nothing to review</b>\n\nAll collected videos have been reviewed. "
        "Share a TikTok or Instagram link to collect more.",
        kb.as_markup(),
    )


# ---- library -----------------------------------------------------------------------------


def _next(values: list[str], current: str) -> str:
    try:
        return values[(values.index(current) + 1) % len(values)]
    except ValueError:
        return values[0]


async def library(app: AppContext, f: Lib) -> Screen:
    status_key = f.s if f.s in LIB_STATUS_FILTERS else "active"
    platform = f.p if f.p in LIB_PLATFORMS else "all"
    label, statuses, saved = LIB_STATUS_FILTERS[status_key]
    if status_key == "saved":
        statuses = [s.value for s in ACTIVE_LIBRARY_STATUSES] + ["REJECTED"]
    plat = None if platform == "all" else platform
    total = await app.repos.media.count(statuses, plat, saved)
    pages = _pages(total)
    page = min(max(f.pg, 0), pages - 1)
    items = await app.repos.media.list(
        statuses, plat, saved, newest_first=f.o != "old", limit=PAGE_SIZE, offset=page * PAGE_SIZE
    )
    order_label = "Oldest first" if f.o == "old" else "Newest first"
    plat_label = "All platforms" if platform == "all" else platform_name(platform)
    lines = [
        "📚 <b>Media Library</b>",
        f"{label} · {plat_label} · {order_label}",
        f"{total} video(s)",
        "",
    ]
    if not items:
        lines.append("<i>No videos match these filters.</i>")
    for n, item in enumerate(items, start=page * PAGE_SIZE + 1):
        lines.append(f"<b>{n}.</b> {short_line(item)}")
    kb = InlineKeyboardBuilder()
    for n, item in enumerate(items, start=page * PAGE_SIZE + 1):
        creator = f"@{item.creator}" if item.creator else platform_name(item.platform)
        kb.button(
            text=f"{n}. {truncate(creator, 18)}",
            callback_data=Act(a="view", id=item.id, c=CTX_LIBRARY).pack(),
        )
    kb.adjust(2)
    statuses_keys = list(LIB_STATUS_FILTERS)
    kb.row(
        InlineKeyboardButton(
            text=f"🎯 {label}",
            callback_data=Lib(p=platform, s=_next(statuses_keys, status_key), o=f.o, pg=0).pack(),
        ),
        InlineKeyboardButton(
            text=f"🌐 {plat_label}",
            callback_data=Lib(p=_next(LIB_PLATFORMS, platform), s=status_key, o=f.o, pg=0).pack(),
        ),
    )
    kb.row(
        InlineKeyboardButton(
            text=f"↕️ {order_label}",
            callback_data=Lib(
                p=platform, s=status_key, o="new" if f.o == "old" else "old", pg=0
            ).pack(),
        )
    )
    _pager(kb, page, pages, lambda pg: Lib(p=platform, s=status_key, o=f.o, pg=pg).pack())
    kb.row(HOME_BTN)
    lines.append("")
    lines.append("<i>Tap 🎯 / 🌐 / ↕️ to change the filter, status and sort order.</i>")
    return "\n".join(lines), kb.as_markup()


# ---- queue & history ---------------------------------------------------------------------


async def queue(app: AppContext, page: int = 0) -> Screen:
    tz = app.settings.current.tz
    total = await app.repos.media.count(["QUEUED"])
    pages = _pages(total)
    page = min(max(page, 0), pages - 1)
    items = await app.repos.media.queue(limit=PAGE_SIZE, offset=page * PAGE_SIZE)
    lines = [
        "📅 <b>Posting Queue</b>",
        f"{total} video(s) · times shown in <code>{esc(tz.key)}</code>",
        "<i>RepostKit prepares and reminds — you publish manually "
        "(auto-publishing is planned for V1.1).</i>",
        "",
    ]
    if not items:
        lines.append("The queue is empty. Approve videos and tap <b>📅 Add to Queue</b>.")
    kb = InlineKeyboardBuilder()
    for item in items:
        when = f"⏰ {fmt_local(item.scheduled, tz)}" if item.scheduled_at else "no time set"
        who = "@" + item.creator if item.creator else platform_name(item.platform)
        lines.append(f"<b>#{item.queue_position}</b> {esc(who)} · {when}")
        kb.button(
            text=f"#{item.queue_position} {truncate(who, 20)}",
            callback_data=Act(a="view", id=item.id, c=CTX_QUEUE).pack(),
        )
    kb.adjust(2)
    _pager(kb, page, pages, lambda pg: QPage(pg=pg).pack())
    kb.row(HOME_BTN)
    return "\n".join(lines), kb.as_markup()


async def history(app: AppContext, page: int = 0) -> Screen:
    tz = app.settings.current.tz
    total = await app.repos.media.count(["MARKED_PUBLISHED"])
    pages = _pages(total)
    page = min(max(page, 0), pages - 1)
    items = await app.repos.media.list(
        ["MARKED_PUBLISHED"], limit=PAGE_SIZE, offset=page * PAGE_SIZE
    )
    failed = await app.repos.jobs.count_by_status([JobStatus.FAILED.value])
    lines = ["🕘 <b>History</b>", f"{total} video(s) manually marked as published", ""]
    kb = InlineKeyboardBuilder()
    if not items:
        lines.append("<i>Nothing marked as published yet.</i>")
    for item in items:
        when = fmt_local(from_iso(item.published_at), tz) if item.published_at else "—"
        who = "@" + item.creator if item.creator else platform_name(item.platform)
        lines.append(f"📤 {esc(who)} · {when}")
        kb.button(
            text=f"📤 {truncate(who, 20)}",
            callback_data=Act(a="view", id=item.id, c=CTX_HISTORY).pack(),
        )
    kb.adjust(2)
    _pager(kb, page, pages, lambda pg: HPage(pg=pg).pack())
    kb.row(
        InlineKeyboardButton(text="🧾 Activity Log", callback_data=Nav(to="activity").pack()),
        InlineKeyboardButton(
            text=f"⚠️ Failed Jobs ({failed})", callback_data=Nav(to="failed").pack()
        ),
    )
    kb.row(HOME_BTN)
    return "\n".join(lines), kb.as_markup()


async def activity(app: AppContext) -> Screen:
    tz = app.settings.current.tz
    events = await app.repos.events.recent(20)
    lines = ["🧾 <b>Activity Log</b> (latest 20)", ""]
    if not events:
        lines.append("<i>No activity yet.</i>")
    icon = {"error": "⚠️", "warning": "⚠️"}
    for ev in events:
        lines.append(
            f"{icon.get(ev.level, '•')} <code>{fmt_local(from_iso(ev.created_at), tz)}</code> "
            f"{esc(ev.message)}"
        )
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text="⬅️ History", callback_data=HPage(pg=0).pack()), HOME_BTN)
    return "\n".join(lines), kb.as_markup()


async def failed_jobs(app: AppContext, page: int = 0) -> Screen:
    tz = app.settings.current.tz
    total = await app.repos.jobs.count_by_status([JobStatus.FAILED.value])
    pages = _pages(total)
    page = min(max(page, 0), pages - 1)
    jobs = await app.repos.jobs.list_by_status(
        [JobStatus.FAILED.value], limit=PAGE_SIZE, offset=page * PAGE_SIZE
    )
    lines = ["⚠️ <b>Failed Jobs</b>", f"{total} job(s) — URLs are kept so you can retry.", ""]
    kb = InlineKeyboardBuilder()
    if not jobs:
        lines.append("<i>No failed jobs. 🎉</i>")
    for job in jobs:
        lines.append(
            f"<b>#{job.id}</b> {platform_name(job.platform)} · {esc(job.error_code or '?')} · "
            f"{fmt_local(from_iso(job.finished_at or job.updated_at), tz)}"
        )
        kb.button(
            text=f"#{job.id} {platform_name(job.platform)}",
            callback_data=JobCB(a="view", id=job.id).pack(),
        )
    kb.adjust(2)
    _pager(kb, page, pages, lambda pg: FPage(pg=pg).pack())
    kb.row(
        InlineKeyboardButton(text="🩺 Diagnostics", callback_data=Nav(to="diag").pack()), HOME_BTN
    )
    return "\n".join(lines), kb.as_markup()


def job_detail(job: Job, tz) -> Screen:  # type: ignore[no-untyped-def]
    from app.bot.cards import job_failed_keyboard

    lines = [
        f"⚠️ <b>Job #{job.id}</b>",
        f"Platform: {platform_name(job.platform)}",
        f"Status: {esc(job.status)} · attempts: {job.attempts}",
        f"Received: {fmt_local(from_iso(job.created_at), tz)}",
        f"URL: {esc(job.url)}",
        f"Error: {esc(job.error_message or '—')}",
    ]
    kb = job_failed_keyboard(job, back=True) if job.job_status == JobStatus.FAILED else None
    if kb is None:
        b = InlineKeyboardBuilder()
        b.row(
            InlineKeyboardButton(text="⬅️ Failed Jobs", callback_data=Nav(to="failed").pack()),
            HOME_BTN,
        )
        kb = b.as_markup()
    return "\n".join(lines), kb


# ---- captions ----------------------------------------------------------------------------

_SAMPLE = CaptionContext(
    "originalcreator",
    "tiktok",
    "https://www.tiktok.com/@originalcreator/video/1",
    "Original caption",
)


async def captions(app: AppContext) -> Screen:
    s = app.settings.current
    presets = await app.repos.presets.list()
    groups = await app.repos.hashtags.list()
    default_preset = next((p for p in presets if p.id == s.default_preset_id), None)
    default_group = next((g for g in groups if g.id == s.default_hashtag_group_id), None)
    lines = [
        "✍️ <b>Caption Presets</b>",
        "",
        f"New videos: <b>{CAPTION_MODE_LABELS[s.caption_mode]}</b>",
        f"Default preset: {esc(default_preset.name) if default_preset else '—'}",
        f"Default hashtags: {esc(default_group.name) if default_group else '—'}",
        "",
        "Variables: <code>{creator}</code> <code>{platform}</code> <code>{source_url}</code> "
        "<code>{original_caption}</code>",
    ]
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(
            text=f"🔁 Mode: {CAPTION_MODE_LABELS[s.caption_mode]}",
            callback_data=Cap(a="mode").pack(),
        )
    )
    for p in presets[:20]:
        star = " ⭐" if p.id == s.default_preset_id else ""
        kb.row(
            InlineKeyboardButton(
                text=f"📝 {p.name}{star}", callback_data=Cap(a="pv", id=p.id).pack()
            )
        )
    kb.row(
        InlineKeyboardButton(text="➕ New Preset", callback_data=Cap(a="pn").pack()),
        InlineKeyboardButton(
            text=f"#️⃣ Hashtag Groups ({len(groups)})", callback_data=Cap(a="hl").pack()
        ),
    )
    kb.row(HOME_BTN)
    return "\n".join(lines), kb.as_markup()


def preset_detail(app: AppContext, p: CaptionPreset) -> Screen:
    is_default = app.settings.current.default_preset_id == p.id
    example = render_template(p.template, _SAMPLE)
    text = (
        f"📝 <b>Preset: {esc(p.name)}</b>{' ⭐ default' if is_default else ''}\n\n"
        f"<b>Template:</b>\n<pre>{esc(p.template)}</pre>\n"
        f"<b>Example:</b>\n<blockquote>{esc(truncate(example, 800))}</blockquote>"
    )
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(text="✏️ Edit Template", callback_data=Cap(a="pe", id=p.id).pack()),
        InlineKeyboardButton(
            text="☆ Unset Default" if is_default else "⭐ Make Default",
            callback_data=Cap(a="pundef" if is_default else "pdef", id=p.id).pack(),
        ),
    )
    kb.row(
        InlineKeyboardButton(text="🗑️ Delete", callback_data=Cap(a="pd", id=p.id).pack()),
        InlineKeyboardButton(text="⬅️ Presets", callback_data=Nav(to="captions").pack()),
    )
    return text, kb.as_markup()


async def groups(app: AppContext) -> Screen:
    s = app.settings.current
    items = await app.repos.hashtags.list()
    lines = ["#️⃣ <b>Hashtag Groups</b>", ""]
    if not items:
        lines.append("<i>No groups yet.</i>")
    kb = InlineKeyboardBuilder()
    for g in items[:20]:
        star = " ⭐" if g.id == s.default_hashtag_group_id else ""
        lines.append(f"<b>{esc(g.name)}</b>{star}: {esc(truncate(g.tags, 120))}")
        kb.row(
            InlineKeyboardButton(
                text=f"#️⃣ {g.name}{star}", callback_data=Cap(a="hv", id=g.id).pack()
            )
        )
    lines += ["", "<i>⭐ The default group is appended to new captions automatically.</i>"]
    kb.row(
        InlineKeyboardButton(text="➕ New Group", callback_data=Cap(a="hn").pack()),
        InlineKeyboardButton(text="⬅️ Presets", callback_data=Nav(to="captions").pack()),
    )
    return "\n".join(lines), kb.as_markup()


def group_detail(app: AppContext, g: HashtagGroup) -> Screen:
    is_default = app.settings.current.default_hashtag_group_id == g.id
    text = (
        f"#️⃣ <b>Hashtag group: {esc(g.name)}</b>{' ⭐ default' if is_default else ''}\n\n"
        f"<code>{esc(g.tags)}</code>"
    )
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(text="✏️ Edit Tags", callback_data=Cap(a="he", id=g.id).pack()),
        InlineKeyboardButton(
            text="☆ Unset Default" if is_default else "⭐ Make Default",
            callback_data=Cap(a="hundef" if is_default else "hdef", id=g.id).pack(),
        ),
    )
    kb.row(
        InlineKeyboardButton(text="🗑️ Delete", callback_data=Cap(a="hd", id=g.id).pack()),
        InlineKeyboardButton(text="⬅️ Groups", callback_data=Cap(a="hl").pack()),
    )
    return text, kb.as_markup()


def confirm(text: str, yes: str, no: str, yes_label: str = "🗑️ Yes, delete") -> Screen:
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(text=yes_label, callback_data=yes),
        InlineKeyboardButton(text="✖️ Cancel", callback_data=no),
    )
    return text, kb.as_markup()


# ---- settings & storage ------------------------------------------------------------------


def _onoff(value: bool) -> str:
    return "On" if value else "Off"


def settings_screen(app: AppContext) -> Screen:
    s = app.settings.current
    lines = [
        "⚙️ <b>Settings</b>",
        "",
        f"⬇️ Download quality: <b>{QUALITY_LABELS[s.download_quality]}</b>",
        f"🖼️ Preview quality: <b>{PREVIEW_LABELS[s.preview_quality]}</b>",
        f"✍️ Default caption: <b>{CAPTION_MODE_LABELS[s.caption_mode]}</b>",
        f"🌍 Time zone: <b>{esc(s.timezone)}</b>",
        f"♻️ Duplicate detection: <b>{_onoff(s.duplicate_detection)}</b>",
        f"⏰ Posting reminders: <b>{_onoff(s.reminders_enabled)}</b>",
        f"🔔 Error notifications: <b>{_onoff(s.error_notifications)}</b>",
        f"🗄️ Media retention: <b>{retention_label(s.retention_days)}</b>",
        f"🧹 Automatic cleanup: <b>{_onoff(s.auto_cleanup)}</b>",
        f"🚦 Concurrent downloads: <b>{s.max_concurrent_downloads}</b>",
        "",
        "<i>Tap a setting to change it. Secrets (bot token, cookies) stay in your .env file.</i>",
    ]
    kb = InlineKeyboardBuilder()

    def b(label: str, key: str) -> InlineKeyboardButton:
        return InlineKeyboardButton(text=label, callback_data=Set(k=key).pack())

    kb.row(b("⬇️ Quality", "dq"), b("🖼️ Preview", "pq"))
    kb.row(b("✍️ Captions", "cm"), b("🌍 Time Zone", "tz"))
    kb.row(b("♻️ Duplicates", "dup"), b("⏰ Reminders", "rem"))
    kb.row(b("🔔 Error Alerts", "err"), b("🗄️ Retention", "ret"))
    kb.row(b("🧹 Auto Cleanup", "ac"), b("🚦 Concurrency", "mcd"))
    kb.row(b("💾 Storage", "sto"))
    kb.row(HOME_BTN)
    return "\n".join(lines), kb.as_markup()


def timezone_menu(app: AppContext) -> Screen:
    current = app.settings.current.timezone
    text = (
        "🌍 <b>Time zone</b>\n\n"
        f"Current: <code>{esc(current)}</code>\n"
        "Pick one below or tap ✍️ to type any IANA name (e.g. <code>Europe/Paris</code>)."
    )
    kb = InlineKeyboardBuilder()
    for i, zone in enumerate(COMMON_TIMEZONES):
        kb.button(text=("✅ " if zone == current else "") + zone, callback_data=Tz(i=i).pack())
    kb.adjust(2)
    kb.row(InlineKeyboardButton(text="✍️ Type Another", callback_data=Tz(i=-1).pack()))
    kb.row(InlineKeyboardButton(text="⬅️ Settings", callback_data=Nav(to="settings").pack()))
    return text, kb.as_markup()


async def storage_screen(app: AppContext) -> Screen:
    s = app.settings.current
    usage = app.storage.usage()
    candidates, size = await app.cleanup.retention_preview()
    eligible = ", ".join(
        x.replace("MARKED_PUBLISHED", "published").lower() for x in RETENTION_ELIGIBLE
    )
    lines = [
        "💾 <b>Storage</b>",
        "",
        f"Originals: {fmt_size(usage.originals)}",
        f"Previews: {fmt_size(usage.previews)}",
        f"Thumbnails: {fmt_size(usage.thumbnails)}",
        f"Temporary files: {fmt_size(usage.temp)}",
        f"Database: {fmt_size(usage.database)} · Logs: {fmt_size(usage.logs)}",
        f"Free disk space: {fmt_size(usage.free) if usage.free is not None else 'unknown'}",
        "",
        f"Retention: <b>{retention_label(s.retention_days)}</b> · "
        f"automatic cleanup <b>{_onoff(s.auto_cleanup)}</b>",
        f"<i>Retention only removes {eligible} videos that are not ⭐ saved. "
        "Pending, approved and queued videos are never removed automatically.</i>",
    ]
    if s.retention_days:
        lines.append(f"Eligible now: {len(candidates)} video(s), {fmt_size(size)}")
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(text="🧽 Clean Temporary Files", callback_data=Stor(a="tmp").pack())
    )
    if s.retention_days and candidates:
        kb.row(
            InlineKeyboardButton(
                text=f"🧹 Run Retention Cleanup ({len(candidates)})",
                callback_data=Stor(a="ret").pack(),
            )
        )
    kb.row(
        InlineKeyboardButton(text="⬅️ Settings", callback_data=Nav(to="settings").pack()), HOME_BTN
    )
    return "\n".join(lines), kb.as_markup()


# ---- diagnostics & help ------------------------------------------------------------------


async def diagnostics(app: AppContext) -> Screen:
    report = await app.diagnostics.health()
    lines = [f"🩺 <b>Diagnostics</b> · overall {ICONS[report.overall]}", ""]
    for check in report.checks:
        lines.append(f"{ICONS[check.status]} <b>{esc(check.name)}:</b> {esc(check.detail)}")
    recent = await app.repos.jobs.recent_failures(3)
    if recent:
        lines += ["", "<b>Recent extraction failures:</b>"]
        for job in recent:
            lines.append(
                f"• #{job.id} {platform_name(job.platform)} — {esc(job.error_code or '?')}: "
                f"{esc(truncate(job.error_message or '', 80))}"
            )
    lines += [
        "",
        "<i>“Verified” means a real download succeeded. If extraction starts failing, "
        "update yt-dlp (see README → Updating).</i>",
    ]
    failed = await app.repos.jobs.count_by_status([JobStatus.FAILED.value])
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(text="🔄 Refresh", callback_data=Nav(to="diag").pack()),
        InlineKeyboardButton(
            text=f"⚠️ Failed Jobs ({failed})", callback_data=Nav(to="failed").pack()
        ),
    )
    kb.row(
        InlineKeyboardButton(
            text="📤 Export Diagnostic Report", callback_data=JobCB(a="export", id=0).pack()
        )
    )
    kb.row(HOME_BTN)
    return "\n".join(lines), kb.as_markup()


def help_screen() -> Screen:
    text = (
        f"❓ <b>{APP_NAME} Help</b>\n\n"
        "<b>Collect:</b> share a TikTok or Instagram link to this chat (from the app's "
        "Share menu, or paste it). RepostKit downloads the video, stores the original, "
        "and sends you a preview with actions.\n\n"
        "<b>Review:</b> ✅ Approve (ready for posting later), 📅 Add to Queue, ✏️ Edit Caption, "
        "📥 Save Video (sends you the file and keeps it ⭐), 🚫 Reject (hide, recoverable), "
        "🗑️ Discard (delete files).\n\n"
        "<b>Queue:</b> order your upcoming posts, plan times and get reminders. "
        "<b>V1 never publishes for you</b> — post manually, then tap 📤 Mark as Published.\n\n"
        "<b>Commands</b>\n"
        "/menu — dashboard\n"
        "/review — review new videos\n"
        "/queue — posting queue\n"
        "/library — media library\n"
        "/history — published & activity\n"
        "/captions — caption presets\n"
        "/settings — preferences\n"
        "/health — diagnostics\n"
        "/cancel — cancel the current input\n\n"
        "<i>Only download content you own or are authorised to repost.</i>"
    )
    kb = InlineKeyboardBuilder()
    kb.row(HOME_BTN)
    return text, kb.as_markup()
