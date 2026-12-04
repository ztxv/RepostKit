import {
  AlarmClock,
  AlertTriangle,
  Bell,
  Bot,
  CalendarClock,
  CalendarX2,
  Check,
  FileText,
  Hand,
  Pause,
  Play,
  Rows3,
  ShieldCheck,
  Timer,
  Zap,
} from "lucide-react";
import { useState } from "react";
import { SheetFrame, usePicker } from "../components/sheet";
import { Button, Cell, ErrorState, Group, ListSkeleton, Screen } from "../components/ui";
import { errorMessage, post, put } from "../lib/api";
import { dateTime, plural, relative } from "../lib/format";
import { useNav } from "../lib/nav";
import { useAutomation, useAutomationMutation, useSettingsMutation } from "../lib/queries";
import { haptic } from "../lib/telegram";
import { useToast } from "../lib/toast";
import type { ActivationSummary, AutomationData } from "../lib/types";

type Mode = "manual" | "instant" | "delayed";

const MODE_INFO: Record<Mode, { title: string; text: string; icon: typeof Bot }> = {
  manual: { title: "Manual Review", text: "Every video waits for you. Nothing is published unless you publish it.", icon: Hand },
  instant: { title: "Instant Auto-Publish", text: "New links are published as soon as they finish processing.", icon: Zap },
  delayed: { title: "Delayed Auto-Publish", text: "New links are published after a delay you choose.", icon: Timer },
};

const UNITS = [
  { value: 1, label: "minutes" },
  { value: 60, label: "hours" },
  { value: 1440, label: "days" },
];

/** Publishing Automation (V2.4): mode, master pause, and how automatic posts behave. */
export function AutomationSettings({ enter }: { enter?: string }) {
  const q = useAutomation();
  const d = q.data;
  const nav = useNav();
  const toast = useToast();
  const pick = usePicker();
  const settings = useSettingsMutation();
  const mode = useAutomationMutation((body: { mode: Mode; confirm?: boolean; cancel_existing?: boolean }) => put<AutomationData>("api/automation/mode", body));
  const pause = useAutomationMutation(() => post<AutomationData>("api/automation/pause"));
  const resume = useAutomationMutation(() => post<AutomationData>("api/automation/resume"));

  const set = (changes: Record<string, unknown>, msg?: string) =>
    settings.mutate(changes, {
      onSuccess: () => {
        void q.refetch();
        if (msg) toast.success(msg);
      },
      onError: (e) => toast.error(errorMessage(e)),
    });

  const current = (d?.status.mode ?? "manual") as Mode;

  const chooseMode = (m: Mode) => {
    if (!d || m === current) return;
    if (m === "manual") {
      if (d.pending_auto > 0) {
        nav.openSheet((close) => <ManualSheet count={d.pending_auto} close={close} onPick={(cancel) => switchManual(cancel)} />);
      } else switchManual(true);
      return;
    }
    if (!d.status.instagram_configured) {
      toast.error("Instagram publishing isn't configured. Set it up under Accounts first.");
      return;
    }
    nav.openSheet((close) => <ActivateSheet summary={d.summaries[m]} close={close} onConfirm={() => activate(m, close)} pending={mode.isPending} />);
  };

  const activate = (m: Mode, close: () => void) =>
    mode.mutate(
      { mode: m, confirm: true },
      {
        onSuccess: () => {
          haptic.notify("success");
          toast.success(`${MODE_INFO[m].title} is on for links you send from now on`);
          close();
        },
        onError: (e) => toast.error(errorMessage(e)),
      },
    );

  const switchManual = (cancel: boolean) =>
    mode.mutate(
      { mode: "manual", cancel_existing: cancel },
      {
        onSuccess: (r) => {
          const n = (r as AutomationData).result?.canceled ?? 0;
          toast.success(cancel && n ? `Manual Review · ${plural(n, "schedule")} canceled` : "Manual Review — nothing new publishes automatically");
        },
        onError: (e) => toast.error(errorMessage(e)),
      },
    );

  const togglePause = () => {
    if (!d) return;
    const m = d.status.paused ? resume : pause;
    m.mutate(undefined, {
      onSuccess: (r) => {
        const res = (r as AutomationData).result;
        if (d.status.paused) toast.success(res?.overdue ? `Resumed · ${plural(res.overdue, "overdue publication")} (${overdueNote(res.policy)})` : "Automatic publishing resumed");
        else toast.success("Automatic publishing paused");
      },
      onError: (e) => toast.error(errorMessage(e)),
    });
  };

  const durationPicker = (key: "automation_delay_minutes" | "automation_interval_minutes", title: string, options: { value: number; label: string }[], max: number, allowOff: boolean) => {
    const value = d!.values[key];
    pick(title, [...options, { value: -1, label: "Custom…" }], options.some((o) => o.value === value) ? value : -1, (v) => {
      if (v !== -1) return set({ [key]: v });
      nav.openSheet((close) => <CustomDuration title={title} value={value} max={max} allowOff={allowOff} close={close} onSave={(m) => set({ [key]: m })} />);
    });
  };

  return (
    <Screen title="Publishing automation" enter={enter}>
      {!d ? (
        q.isError ? (
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        ) : (
          <div className="section">
            <ListSkeleton thumb={false} count={4} />
          </div>
        )
      ) : (
        <>
          <StatusCard d={d} onToggle={togglePause} busy={pause.isPending || resume.isPending} />

          <div className="section">
            <h2 className="section-label">Publishing mode</h2>
            <div className="stack gap-8" role="radiogroup" aria-label="Publishing mode">
              {(Object.keys(MODE_INFO) as Mode[]).map((m) => {
                const info = MODE_INFO[m];
                const on = current === m;
                return (
                  <button key={m} type="button" role="radio" aria-checked={on} className={`card mode-card${on ? " on" : ""}`} onClick={() => chooseMode(m)} disabled={mode.isPending} data-testid={`mode-${m}`}>
                    <span className={`cell-icon${m === "manual" ? " gray" : m === "instant" ? " amber" : " blue"}`}>
                      <info.icon size={17} />
                    </span>
                    <span className="grow" style={{ minWidth: 0 }}>
                      <span className="strong" style={{ display: "block" }}>
                        {info.title}
                        {m === "manual" && <span className="faint small"> · default</span>}
                      </span>
                      <span className="muted small">{m === "delayed" && on ? `${info.text} Currently ${d.summaries.delayed.delay_label}.` : info.text}</span>
                    </span>
                    {on && <Check size={20} className="check" aria-hidden />}
                  </button>
                );
              })}
            </div>
            <p className="faint tiny" style={{ margin: "8px 4px 0" }}>
              Automatic modes apply only to links you send after turning them on — videos already in your library are never enrolled. You can still authorize single videos from their page in any mode.
            </p>
          </div>

          {current !== "manual" && (
            <Group label="Automatic posts" foot="Delay changes apply to links you send afterwards. Spacing also counts manual publications, so nothing posts too close to something you published yourself.">
              {current === "delayed" && (
                <Cell icon={Timer} title="Publish after" sub="Counted from when processing finishes" value={labelFor(d.options.delays, d.values.automation_delay_minutes)} chevron onClick={() => durationPicker("automation_delay_minutes", "Publish after", d.options.delays, 30 * 1440, false)} />
              )}
              <Cell icon={Rows3} title="Space out automatic posts" sub="Minimum gap between publications" value={labelFor(d.options.intervals, d.values.automation_interval_minutes)} chevron onClick={() => durationPicker("automation_interval_minutes", "Space out automatic posts", d.options.intervals, 7 * 1440, true)} />
              <Cell
                icon={FileText}
                title="Caption"
                sub="Rendered once when the link is accepted — editable until it publishes"
                value={labelFor(d.options.captions, d.values.automation_caption)}
                chevron
                onClick={() =>
                  pick("Caption for automatic posts", d.options.captions, d.values.automation_caption, (v) => {
                    if (v === "preset" && !d.values.automation_preset_id && d.options.presets[0]) set({ automation_caption: v, automation_preset_id: d.options.presets[0].value });
                    else set({ automation_caption: v });
                  })
                }
              />
              {d.values.automation_caption === "preset" && (
                <Cell
                  icon={FileText}
                  title="Preset"
                  sub={d.options.presets.length ? "If it's deleted, the video's own caption is used" : "No presets yet — the video's own caption is used"}
                  value={d.values.automation_preset_id ? labelFor(d.options.presets, d.values.automation_preset_id) : "Default"}
                  chevron={d.options.presets.length > 0}
                  onClick={() => d.options.presets.length && pick("Caption preset", d.options.presets, d.values.automation_preset_id ?? d.options.presets[0].value, (v) => set({ automation_preset_id: v }))}
                />
              )}
            </Group>
          )}

          <Group label="Safety" foot="If RepostKit was off or paused when something was due, the missed-publication rule decides what happens. Overdue posts are never published in a burst.">
            <Cell icon={CalendarX2} title="Missed publications" value={labelFor(d.options.missed, d.values.automation_missed_policy)} chevron onClick={() => pick("Missed publications", d.options.missed, d.values.automation_missed_policy, (v) => set({ automation_missed_policy: v }))} />
            <Cell icon={AlarmClock} title="Heads-up before publishing" value={labelFor(d.options.upcoming, d.values.automation_upcoming_minutes)} chevron onClick={() => pick("Heads-up before publishing", d.options.upcoming, d.values.automation_upcoming_minutes, (v) => set({ automation_upcoming_minutes: v }))} />
            <Cell icon={Bell} tone="amber" title="Notifications" sub="Scheduled, upcoming, published, failed, missed" chevron onClick={() => nav.push({ name: "notifications" })} />
            <Cell icon={CalendarClock} tone="blue" title="Scheduled publications" sub="Edit, reschedule or cancel in the queue" value={String(d.status.scheduled + d.status.paused_items + d.status.attention)} chevron onClick={() => nav.switchTab("queue")} />
          </Group>

          <div className="section">
            <p className="faint tiny" style={{ margin: "0 4px" }}>
              Reminders are separate: a reminder only messages you and never publishes. RepostKit publishes one video at a time per account, and only while it's running on your computer. Once Instagram has started publishing a video it can't be stopped.
            </p>
          </div>
        </>
      )}
    </Screen>
  );
}

function labelFor<T>(opts: { value: T; label: string }[], v: T): string {
  const hit = opts.find((o) => o.value === v);
  if (hit) return hit.label;
  return typeof v === "number" ? minutesLabel(v) : String(v ?? "");
}

function minutesLabel(m: number): string {
  if (m === 0) return "Off";
  if (m % 1440 === 0) return plural(m / 1440, "day");
  if (m % 60 === 0) return plural(m / 60, "hour");
  return plural(m, "minute");
}

function overdueNote(policy?: string): string {
  return policy === "publish" ? "they'll publish one at a time" : policy === "cancel" ? "they'll be canceled" : "held for your review";
}

function StatusCard({ d, onToggle, busy }: { d: AutomationData; onToggle: () => void; busy: boolean }) {
  const s = d.status;
  const tone = s.paused ? "warn" : s.state === "instagram_unavailable" ? "error" : s.state === "active" ? "ok" : "info";
  const headline = s.paused
    ? "Automatic publishing is paused"
    : s.state === "instagram_unavailable"
      ? "Instagram isn't available"
      : s.mode === "manual"
        ? "Manual Review"
        : `${s.mode_label} is on`;
  return (
    <div className="section">
      <div className="card card-pad stack gap-10" data-testid="automation-status">
        <div className="row gap-12">
          <span className={`cell-icon ${tone === "ok" ? "green" : tone === "warn" ? "amber" : tone === "error" ? "red" : "gray"}`}>{s.paused ? <Pause size={17} /> : <Bot size={17} />}</span>
          <span className="grow" style={{ minWidth: 0 }}>
            <span className="strong" style={{ display: "block" }}>
              {headline}
            </span>
            <span className="muted small">
              {s.account_name ? `@${s.account_name.replace(/^@/, "")}` : s.instagram_configured ? "Instagram account configured" : "Instagram not set up"}
              {s.enabled_at && s.mode !== "manual" ? ` · on since ${dateTime(s.enabled_at)}` : ""}
            </span>
          </span>
        </div>
        {(s.scheduled > 0 || s.paused_items > 0 || s.attention > 0 || s.publishing > 0) && (
          <div className="row gap-8" style={{ flexWrap: "wrap" }}>
            {s.publishing > 0 && <span className="pill info">{s.publishing} publishing</span>}
            {s.scheduled > 0 && <span className="pill queued">{s.scheduled} scheduled</span>}
            {s.paused_items > 0 && <span className="pill warn">{s.paused_items} paused</span>}
            {s.attention > 0 && (
              <span className="pill warn">
                <AlertTriangle size={12} aria-hidden /> {s.attention} need attention
              </span>
            )}
            {s.overdue > 0 && <span className="pill failed">{s.overdue} overdue</span>}
          </div>
        )}
        {s.next && (
          <p className="small" style={{ margin: 0 }}>
            Next: <b>{dateTime(s.next.at)}</b> <span className="muted">· {s.paused ? "paused" : relative(s.next.at)}</span>
          </p>
        )}
        {s.last_auto && (
          <p className="muted small" style={{ margin: 0 }}>
            Last automatic publication: {s.last_auto.status.toLowerCase()} {relative(s.last_auto.at)}
          </p>
        )}
        <Button variant={s.paused ? "primary" : "secondary"} block icon={s.paused ? Play : Pause} loading={busy} onClick={onToggle} data-testid="automation-pause-toggle">
          {s.paused ? "Resume automation" : "Pause automation"}
        </Button>
        <p className="faint tiny" style={{ margin: 0 }}>
          {s.paused
            ? "While paused, nothing publishes automatically. Downloads and manual publishing keep working."
            : "Pausing stops new automatic publications. Downloads and manual publishing keep working; a publication already in progress on Instagram can't be stopped."}
        </p>
      </div>
    </div>
  );
}

/** Explicit opt-in: what will happen, to which account, and that the owner is responsible. */
function ActivateSheet({ summary, close, onConfirm, pending }: { summary: ActivationSummary; close: () => void; onConfirm: () => void; pending: boolean }) {
  const [ack, setAck] = useState(false);
  return (
    <SheetFrame
      title={`Turn on ${summary.mode_label}?`}
      onClose={close}
      footer={
        <div className="stack gap-8">
          <Button variant="primary" block icon={ShieldCheck} disabled={!ack} loading={pending} onClick={onConfirm} data-testid="activate-confirm">
            Turn on {summary.mode_label}
          </Button>
          <Button variant="secondary" block onClick={close}>
            Keep Manual Review
          </Button>
        </div>
      }
    >
      <div className="stack gap-12" data-testid="activate-sheet">
        <dl className="kv" style={{ margin: 0 }}>
          <div>
            <dt>Instagram account</dt>
            <dd>{summary.account_name ?? "Configured account"}</dd>
          </div>
          <div>
            <dt>Publishes</dt>
            <dd>{summary.mode === "instant" ? "As soon as processing finishes" : `${summary.delay_label} after processing`}</dd>
          </div>
          <div>
            <dt>Spacing</dt>
            <dd>{summary.interval_label}</dd>
          </div>
          <div>
            <dt>Caption</dt>
            <dd>{summary.caption_label}</dd>
          </div>
          <div>
            <dt>Missed</dt>
            <dd>{summary.missed_policy_label}</dd>
          </div>
        </dl>
        <div className="banner warn small">
          <span>
            Only links you send <b>after</b> turning this on are published automatically — nothing already in your library is affected. Only publish content you own or have permission to repost.
          </span>
        </div>
        <label className="row gap-8 small" style={{ alignItems: "flex-start", cursor: "pointer" }}>
          <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} style={{ marginTop: 3 }} data-testid="activate-ack" />
          <span>I'm authorized to publish the videos I send to this Instagram account, and I want RepostKit to publish them without asking each time.</span>
        </label>
      </div>
    </SheetFrame>
  );
}

function ManualSheet({ count, close, onPick }: { count: number; close: () => void; onPick: (cancel: boolean) => void }) {
  return (
    <SheetFrame title="Switch to Manual Review" onClose={close}>
      <p className="muted small" style={{ margin: "0 4px 14px" }}>
        {plural(count, "video")} {count === 1 ? "is" : "are"} still scheduled to publish automatically. What should happen to {count === 1 ? "it" : "them"}?
      </p>
      <div className="stack gap-8">
        <Button variant="primary" block icon={CalendarX2} onClick={() => (close(), onPick(true))} data-testid="manual-cancel">
          Cancel those schedules (recommended)
        </Button>
        <Button variant="secondary" block icon={CalendarClock} onClick={() => (close(), onPick(false))} data-testid="manual-keep">
          Keep them scheduled
        </Button>
      </div>
      <p className="faint tiny" style={{ margin: "10px 4px 0" }}>
        Canceled videos stay in your queue with their captions. Videos already publishing can't be stopped.
      </p>
    </SheetFrame>
  );
}

function CustomDuration({ title, value, max, allowOff, close, onSave }: { title: string; value: number; max: number; allowOff: boolean; close: () => void; onSave: (minutes: number) => void }) {
  const initUnit = value && value % 1440 === 0 ? 1440 : value && value % 60 === 0 ? 60 : 1;
  const [unit, setUnit] = useState(initUnit);
  const [n, setN] = useState(String(value ? value / initUnit : ""));
  const minutes = Math.round(Number(n) * unit);
  const valid = Number.isFinite(minutes) && Number(n) > 0 && Number.isInteger(Number(n)) && minutes <= max;
  return (
    <SheetFrame
      title={title}
      onClose={close}
      footer={
        <Button variant="primary" block disabled={!valid} onClick={() => (onSave(minutes), close())}>
          Save
        </Button>
      }
    >
      <div className="row gap-8">
        <input className="input grow" inputMode="numeric" type="number" min={1} value={n} onChange={(e) => setN(e.target.value)} aria-label="Amount" />
        <select className="input" value={unit} onChange={(e) => setUnit(Number(e.target.value))} aria-label="Unit">
          {UNITS.map((u) => (
            <option key={u.value} value={u.value}>
              {u.label}
            </option>
          ))}
        </select>
      </div>
      <p className="faint tiny" style={{ margin: "8px 4px 0" }}>
        Up to {minutesLabel(max)}.{allowOff ? " Choose “Off” in the list to disable spacing." : ""} {n && !valid ? "Enter a whole number within the limit." : ""}
      </p>
    </SheetFrame>
  );
}
