import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  BellRing,
  CalendarClock,
  Check,
  Clock,
  Copy,
  Cpu,
  Eraser,
  FileText,
  Film,
  Gauge,
  Globe,
  Link2,
  LayoutDashboard,
  LocateFixed,
  MessageSquareX,
  RefreshCw,
  Send,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import { useJobSheet, JobRow } from "../components/jobs";
import { SheetFrame, useConfirm } from "../components/sheet";
import { Button, CategoryPill, Cell, ErrorState, Group, ListSkeleton, PlatformGlyph, Screen, Section, Segmented } from "../components/ui";
import { errorMessage, post } from "../lib/api";
import { bytes, connectionTone, dateTime, deviceTimezone, plural, relative, zoneCity, zoneOffset } from "../lib/format";
import { useNav } from "../lib/nav";
import { keys, useAccounts, useDiagnostics, useStorage } from "../lib/queries";
import { useToast } from "../lib/toast";
import type { Bootstrap } from "../lib/types";
import { useSettingCells } from "./Settings";

function Loading() {
  return (
    <div className="section">
      <ListSkeleton thumb={false} count={4} />
    </div>
  );
}

export function DownloadsSettings({ enter }: { enter?: string }) {
  const c = useSettingCells();
  return (
    <Screen title="Downloads" enter={enter}>
      {!c.s.data ? (
        c.s.isError ? <ErrorState error={c.s.error} onRetry={() => c.s.refetch()} /> : <Loading />
      ) : (
        <>
          <Group label="Quality" foot="Originals are kept for posting. Previews are smaller copies for quick viewing in Telegram and in this app.">
            {c.choice("download_quality", "Download quality", { icon: Film })}
            {c.choice("preview_quality", "Preview quality", { icon: Gauge })}
          </Group>
          <Group label="Behaviour" foot="With duplicate detection on, a link that's already in your library isn't downloaded again.">
            {c.choice("max_concurrent_downloads", "Parallel downloads", { icon: Cpu })}
            {c.toggle("duplicate_detection", "Duplicate detection", { icon: Copy })}
          </Group>
        </>
      )}
    </Screen>
  );
}

export function ContentSettings({ enter }: { enter?: string }) {
  const c = useSettingCells();
  return (
    <Screen title="Content & schedule" enter={enter}>
      {!c.s.data ? (
        c.s.isError ? <ErrorState error={c.s.error} onRetry={() => c.s.refetch()} /> : <Loading />
      ) : (
        <>
          <Group label="Captions" foot="Applied to newly collected videos. Manage presets under Captions & hashtags.">
            {c.choice("caption_mode", "Caption for new videos", { icon: FileText })}
          </Group>
          <Group label="Schedule" foot="Times in the bot and in this app are shown in this timezone, and reminders use it. Daylight saving time is applied automatically.">
            <TimezoneCell c={c} />
            {c.toggle("reminders_enabled", "Posting reminders", { icon: CalendarClock, sub: "Message you when a queued video is due" })}
          </Group>
        </>
      )}
    </Screen>
  );
}

function zoneLabel(tz: string): string {
  const off = zoneOffset(tz);
  return off && tz !== "UTC" ? `${zoneCity(tz)} · ${off}` : zoneCity(tz);
}

/**
 * Timezone setting: one tap to use this device's zone (detected by the browser), or pick
 * one manually. Stored server-side so the bot (Classic dashboard) and the app agree.
 */
function TimezoneCell({ c }: { c: ReturnType<typeof useSettingCells> }) {
  const nav = useNav();
  const current = String(c.values.timezone ?? "UTC");
  const device = deviceTimezone();
  const common = (c.s.data?.options.timezone ?? []) as string[];
  const zones = [...new Set([...(device ? [device] : []), current, ...common])];
  const mismatch = !!device && device !== current;
  const open = () =>
    nav.openSheet((close) => (
      <SheetFrame title="Timezone" onClose={close}>
        <div className="menu" role="radiogroup" aria-label="Timezone">
          {zones.map((tz) => (
            <button
              key={tz}
              type="button"
              role="radio"
              aria-checked={tz === current}
              className="menu-item radio-item"
              onClick={() => {
                close();
                if (tz !== current) c.set({ timezone: tz }, `Timezone set to ${zoneCity(tz)}`);
              }}
            >
              <span className="grow">
                {zoneLabel(tz)}
                <span className="sub">{tz === device ? `This device · ${tz}` : tz}</span>
              </span>
              {tz === current && <Check size={20} className="check" />}
            </button>
          ))}
        </div>
      </SheetFrame>
    ));
  return (
    <>
      <Cell icon={Globe} title="Timezone" value={zoneLabel(current)} chevron onClick={open} />
      {mismatch && (
        <Cell
          icon={LocateFixed}
          tone="blue"
          title="Use this device's timezone"
          sub={`${zoneLabel(device!)} · detected automatically`}
          onClick={() => c.set({ timezone: device }, `Timezone set to ${zoneCity(device!)}`)}
        />
      )}
    </>
  );
}

export function NotificationSettings({ enter }: { enter?: string }) {
  const c = useSettingCells();
  const events = c.s.data?.options.notifications ?? [];
  return (
    <Screen title="Notifications" enter={enter}>
      {!c.s.data ? (
        c.s.isError ? <ErrorState error={c.s.error} onRetry={() => c.s.refetch()} /> : <Loading />
      ) : (
        <>
          <Group label="Bot messages" foot="Silent messages arrive without a sound. Failed downloads always stay listed in Activity.">
            {events.map((ev) => (
              <div className="cell stacked" key={ev.key}>
                <span className="cell-title">{ev.label}</span>
                <Segmented small label={ev.label} value={String(c.values[ev.key])} onChange={(v) => c.set({ [ev.key]: v })} options={ev.modes.map((m) => ({ value: m.value, label: m.label }))} />
              </div>
            ))}
          </Group>
          <Group label="Errors">{c.toggle("error_notifications", "System error alerts", { icon: BellRing, sub: "Tell me when something needs attention" })}</Group>
        </>
      )}
    </Screen>
  );
}

export function ChatSettings({ enter }: { enter?: string }) {
  const c = useSettingCells();
  const toast = useToast();
  const confirm = useConfirm();
  const qc = useQueryClient();
  const clean = useMutation({
    mutationFn: () => post<{ deleted: number; skipped_old: number; failed: number }>("api/chat/cleanup"),
    onSuccess: (r) => {
      toast.success(`Deleted ${plural(r.deleted, "message")}${r.skipped_old ? ` · ${r.skipped_old} too old for Telegram` : ""}`);
      void qc.invalidateQueries({ queryKey: keys.storage });
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  return (
    <Screen title="Chat tidiness" enter={enter}>
      {!c.s.data ? (
        c.s.isError ? <ErrorState error={c.s.error} onRetry={() => c.s.refetch()} /> : <Loading />
      ) : (
        <>
          <Group label="Automatic" foot="Telegram only lets bots delete messages for 48 hours. Videos and records are never affected.">
            {c.choice("temp_message_minutes", "Delete status messages", { icon: Clock })}
            {c.choice("card_cleanup_hours", "Delete handled video cards", { icon: Trash2 })}
            {c.toggle("delete_link_messages", "Delete links you send", { icon: Link2 })}
            {c.toggle("replace_dashboard", "Keep one dashboard", { icon: LayoutDashboard, sub: "Replace the previous dashboard message" })}
          </Group>
          <div className="section">
            <Button
              variant="secondary"
              block
              icon={MessageSquareX}
              loading={clean.isPending}
              onClick={async () => {
                if (await confirm({ title: "Clean up the chat now?", text: "Deletes RepostKit's own recent messages in your Telegram chat. Videos, captions and records are kept.", confirm: "Clean up" })) clean.mutate();
              }}
            >
              Clean up chat now
            </Button>
          </div>
        </>
      )}
    </Screen>
  );
}

export function StorageSettings({ enter }: { enter?: string }) {
  const q = useStorage();
  const c = useSettingCells();
  const toast = useToast();
  const confirm = useConfirm();
  const qc = useQueryClient();
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: keys.storage });
    void qc.invalidateQueries({ queryKey: keys.dashboard });
  };
  const temp = useMutation({
    mutationFn: () => post<{ removed: number; freed: number }>("api/storage/temp-cleanup"),
    onSuccess: (r) => {
      toast.success(r.removed ? `Freed ${bytes(r.freed)}` : "No temporary files to remove");
      refresh();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const retention = useMutation({
    mutationFn: () => post<{ removed: number; freed: number }>("api/storage/retention-run"),
    onSuccess: (r) => {
      toast.success(`Cleaned ${plural(r.removed, "video")} · freed ${bytes(r.freed)}`);
      refresh();
    },
    onError: (e) => toast.error(errorMessage(e)),
  });
  const d = q.data;
  const parts = d
    ? [
        { label: "Originals", value: d.usage.originals, color: "var(--accent)" },
        { label: "Previews", value: d.usage.previews, color: "var(--accent-2)" },
        { label: "Thumbnails", value: d.usage.thumbnails, color: "var(--info)" },
        { label: "Database & logs", value: d.usage.database + d.usage.logs, color: "var(--success)" },
        { label: "Temporary", value: d.usage.temp, color: "var(--warn)" },
      ]
    : [];
  const sum = parts.reduce((a, p) => a + p.value, 0) || 1;
  return (
    <Screen title="Storage" enter={enter}>
      {q.isError && !d ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : !d ? (
        <Loading />
      ) : (
        <>
          <Section>
            <div className="card card-pad">
              <div className="row" style={{ alignItems: "baseline", justifyContent: "space-between" }}>
                <span className="stat-value">{bytes(d.usage.total)}</span>
                <span className="muted small">{d.usage.free != null ? `${bytes(d.usage.free)} free on disk` : ""}</span>
              </div>
              <div className="usage" style={{ marginTop: 14 }} role="img" aria-label="Storage breakdown">
                {parts.filter((p) => p.value > 0).map((p) => (
                  <i key={p.label} style={{ width: `${(p.value / sum) * 100}%`, background: p.color }} />
                ))}
              </div>
              <div className="legend">
                {parts.map((p) => (
                  <span key={p.label}>
                    <i style={{ background: p.color }} />
                    {p.label} <b className="num">{bytes(p.value)}</b>
                  </span>
                ))}
              </div>
            </div>
          </Section>
          <Group
            label="Retention"
            foot={`Only published, rejected and discarded videos are eligible; their files are deleted after the period, the records stay. ${d.retention.days > 0 ? `${plural(d.retention.eligible_count, "video")} (${bytes(d.retention.eligible_bytes)}) eligible now.` : ""}`}
          >
            {c.s.data && c.choice("retention_days", "Keep files for", { icon: Clock })}
            {c.s.data && c.toggle("auto_cleanup", "Clean up automatically", { icon: RefreshCw })}
          </Group>
          <div className="section stack gap-8">
            <Button
              variant="secondary"
              block
              icon={Trash2}
              disabled={d.retention.days <= 0 || d.retention.eligible_count === 0}
              loading={retention.isPending}
              onClick={async () => {
                if (await confirm({ title: `Delete files of ${plural(d.retention.eligible_count, "video")}?`, text: `Frees about ${bytes(d.retention.eligible_bytes)}. Records stay; this can't be undone.`, confirm: "Delete files", danger: true })) retention.mutate();
              }}
            >
              Run retention now
            </Button>
            <Button variant="ghost" block icon={Eraser} loading={temp.isPending} onClick={() => temp.mutate()}>
              Clear temporary files ({bytes(d.usage.temp)})
            </Button>
          </div>
        </>
      )}
    </Screen>
  );
}

export function AccountsSettings({ boot, enter }: { boot: Bootstrap; enter?: string }) {
  const q = useAccounts();
  const toast = useToast();
  const qc = useQueryClient();
  const check = useMutation({
    mutationFn: () => post("api/instagram/check"),
    onSuccess: () => void qc.invalidateQueries({ queryKey: keys.accounts }),
    onError: (e) => toast.error(errorMessage(e)),
  });
  const d = q.data;
  return (
    <Screen title="Accounts" enter={enter}>
      {q.isError && !d ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : !d ? (
        <Loading />
      ) : (
        <>
          <Group label="Telegram" foot="You're signed in with your Telegram account. Only the owner IDs configured on the server can open this app.">
            <Cell icon={Send} tone="blue" title={d.telegram.bot_username ? `@${d.telegram.bot_username}` : "RepostKit bot"} sub={d.telegram.connected ? "Connected" : "Not running in this process"} />
            <Cell icon={ShieldCheck} tone="green" title={boot.user.first_name} sub={`Owner · ID ${boot.user.id}`} />
          </Group>
          <Group
            label="Instagram"
            foot={
              d.instagram.configured
                ? "Publishing uses the official Instagram Graph API with the token from your server's .env file. Tokens are never shown here."
                : "Instagram publishing is optional. To enable it, add INSTAGRAM_ACCESS_TOKEN and INSTAGRAM_USER_ID to the server's .env file and restart."
            }
          >
            <div className="cell stacked">
              <div className="row gap-8">
                <span className="cell-icon">
                  <PlatformGlyph platform="instagram" size={17} />
                </span>
                <span className="cell-title grow">{d.instagram.account_name ? `@${d.instagram.account_name}` : "Instagram"}</span>
                <span className={`pill ${connectionTone(d.instagram.state)}`}>{d.instagram.label}</span>
              </div>
              {d.instagram.detail && <p className="small muted">{d.instagram.detail}</p>}
              {d.instagram.checked_at && <p className="faint tiny">Last checked {relative(d.instagram.checked_at)}</p>}
              {d.instagram.warnings.map((w) => (
                <p className="small" style={{ color: "var(--warn)" }} key={w}>
                  {w}
                </p>
              ))}
              {d.instagram.configured && (
                <Button size="sm" variant="secondary" icon={RefreshCw} loading={check.isPending} onClick={() => check.mutate()} style={{ alignSelf: "flex-start" }}>
                  Check connection
                </Button>
              )}
            </div>
          </Group>
        </>
      )}
    </Screen>
  );
}

export function DiagnosticsScreen({ boot, enter }: { boot: Bootstrap; enter?: string }) {
  const q = useDiagnostics();
  const toast = useToast();
  const openJob = useJobSheet();
  const report = useMutation({
    mutationFn: () => post<{ message: string }>("api/diagnostics/report"),
    onSuccess: (r) => toast.success(r.message),
    onError: (e) => toast.error(errorMessage(e)),
  });
  const d = q.data;
  return (
    <Screen title="Diagnostics" enter={enter} actions={<Button size="sm" variant="ghost" icon={RefreshCw} loading={q.isFetching && !!d} onClick={() => q.refetch()}>Recheck</Button>}>
      {q.isError && !d ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : !d ? (
        <Loading />
      ) : (
        <>
          <Section>
            <div className="card card-pad row gap-12">
              <div className="grow">
                <div className="strong" style={{ fontSize: 17 }}>
                  {d.overall === "operational" ? "All systems operational" : d.overall === "degraded" ? "Running with warnings" : "Something needs attention"}
                </div>
                <div className="faint small">
                  Up {d.uptime} · checked {relative(d.generated_at)}
                </div>
              </div>
              <CategoryPill category={d.overall} />
            </div>
          </Section>
          <Group label="Components">
            {d.checks.map((c) => (
              <div className="cell" key={c.name}>
                <span className="cell-body">
                  <span className="cell-title" style={{ display: "block" }}>
                    {c.name}
                  </span>
                  <span className="cell-sub" style={{ display: "block" }}>
                    {c.detail}
                  </span>
                </span>
                <CategoryPill category={c.category} />
              </div>
            ))}
          </Group>
          <Group label="Platforms" foot="Platform status is based on recent downloads; there is no live probe of the platforms.">
            {d.platforms.map((p) => (
              <div className="cell" key={p.key}>
                <span className="cell-icon gray">
                  <PlatformGlyph platform={p.key} size={16} />
                </span>
                <span className="cell-body">
                  <span className="cell-title" style={{ display: "block" }}>
                    {p.name}
                  </span>
                  <span className="cell-sub" style={{ display: "block" }}>
                    {p.detail}
                    {p.last_success ? ` · last success ${dateTime(p.last_success)}` : ""}
                  </span>
                </span>
                <CategoryPill category={p.category} />
              </div>
            ))}
          </Group>
          {d.recent_failures.length > 0 && (
            <Section title="Recent failures">
              <div className="card" style={{ padding: "0 14px" }}>
                {d.recent_failures.map((j) => (
                  <JobRow key={j.id} job={j} onOpen={() => openJob(j.id)} />
                ))}
              </div>
            </Section>
          )}
          <Group label="Versions">
            {Object.entries(d.versions).map(([k, v]) => (
              <Cell key={k} title={{ repostkit: "RepostKit", yt_dlp: "yt-dlp", ffmpeg: "FFmpeg", ffprobe: "FFprobe" }[k] ?? k} value={v} />
            ))}
          </Group>
          {boot.features.telegram_delivery && (
            <div className="section">
              <Button variant="secondary" block icon={Send} loading={report.isPending} onClick={() => report.mutate()}>
                Send report to Telegram
              </Button>
              <p className="section-foot">A text report with tokens, IDs and paths redacted — useful when asking for help.</p>
            </div>
          )}
        </>
      )}
    </Screen>
  );
}
