import { useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  Bell,
  Bot,
  CalendarClock,
  CalendarX2,
  CircleCheck,
  Eye,
  Loader2,
  Pause,
  Pencil,
  Play,
  Send,
  Undo2,
} from "lucide-react";
import { useState } from "react";
import { del, errorMessage, get, post, put } from "../lib/api";
import { dateTime, relative, toLocalInput } from "../lib/format";
import { useNav } from "../lib/nav";
import { keys, useAutomationMutation, useMediaAction } from "../lib/queries";
import { haptic } from "../lib/telegram";
import { useToast } from "../lib/toast";
import type { AutoDisplay, AutoSchedule, MediaDetail } from "../lib/types";
import { useCaptionEditor } from "./caption";
import { usePublishSheet } from "./publish";
import { useSchedule } from "./schedule";
import { SheetFrame, useConfirm, useMenu, type MenuItemSpec } from "./sheet";
import { Button, Spinner } from "./ui";

const TONE: Record<AutoDisplay, string> = {
  manual: "info",
  reminder: "approved",
  scheduled: "queued",
  paused: "warn",
  publishing: "info",
  published: "published",
  failed: "failed",
  attention: "warn",
};
const ICON: Record<AutoDisplay, typeof Bot> = {
  manual: Pencil,
  reminder: Bell,
  scheduled: Bot,
  paused: Pause,
  publishing: Loader2,
  published: CircleCheck,
  failed: AlertTriangle,
  attention: AlertTriangle,
};

/** Status pill for an automatic publication (or a reminder / manual item). */
export function AutoPill({ display, label }: { display: AutoDisplay; label: string }) {
  const Icon = ICON[display];
  return (
    <span className={`pill ${TONE[display]}`} data-auto={display}>
      <Icon size={12} aria-hidden /> {label}
    </span>
  );
}

/** "Publishes in 2 hours" / "Was due 3 hours ago" */
export function autoWhen(a: AutoSchedule): string {
  if (a.display === "publishing") return "Publishing now — can no longer be canceled";
  const rel = relative(a.scheduled_at);
  const past = new Date(a.scheduled_at).getTime() < Date.now();
  if (a.display === "scheduled") return past ? "Due now" : `Publishes ${rel}`;
  if (a.display === "paused") return past ? `Was due ${rel}` : `Paused · was set for ${rel}`;
  return a.attention ?? a.display_label;
}

const QUICK: { label: string; body: Record<string, unknown> }[] = [
  { label: "In 15 minutes", body: { delay_minutes: 15 } },
  { label: "In 1 hour", body: { delay_minutes: 60 } },
  { label: "In 3 hours", body: { delay_minutes: 180 } },
  { label: "This evening", body: { text: "20:00" } },
  { label: "Tomorrow 9:00", body: { text: "tomorrow 09:00" } },
  { label: "Tomorrow 18:00", body: { text: "tomorrow 18:00" } },
  { label: "In 2 days", body: { delay_minutes: 2880 } },
  { label: "In 1 week", body: { delay_minutes: 10080 } },
];

interface Preview {
  at: string;
  account_name: string | null;
  configured: boolean;
  caption: string;
}

/**
 * Authorize one video for automatic publication (works in every publishing mode).
 * Two steps: pick a time, then confirm the destination account, time and caption.
 */
export function AutoScheduleSheet({ id, existing, timezone, close }: { id: number; existing: AutoSchedule | null; timezone: string; close: () => void }) {
  const toast = useToast();
  const qc = useQueryClient();
  const [custom, setCustom] = useState(() => toLocalInput(new Date(Date.now() + 2 * 3600_000)));
  const [choice, setChoice] = useState<{ body: Record<string, unknown>; preview: Preview } | null>(null);
  const [loading, setLoading] = useState<string | null>(null);
  const save = useAutomationMutation((body: Record<string, unknown>) =>
    existing ? put<MediaDetail>(`api/schedules/${existing.id}`, body) : post<MediaDetail>(`api/media/${id}/auto-schedule`, body),
  );

  const pick = async (key: string, body: Record<string, unknown>) => {
    setLoading(key);
    try {
      // A delay is fixed into an exact time now, so the confirmation shows what will happen.
      const preview = await post<Preview>(`api/media/${id}/auto-schedule`, { ...body, preview: true });
      haptic.select();
      setChoice({ body: { at: preview.at }, preview });
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setLoading(null);
    }
  };

  const confirm = () =>
    choice &&
    save.mutate(choice.body, {
      onSuccess: (data) => {
        const d = data as MediaDetail;
        qc.setQueryData(keys.detail(id), d);
        haptic.notify("success");
        toast.success(d.auto ? `Publishes automatically ${relative(d.auto.scheduled_at)}` : "Scheduled");
        close();
      },
      onError: (e) => toast.error(errorMessage(e)),
    });

  if (choice) {
    const p = choice.preview;
    return (
      <SheetFrame
        title="Confirm automatic publication"
        onClose={close}
        footer={
          <div className="stack gap-8">
            <Button variant="primary" block icon={Bot} loading={save.isPending} onClick={confirm}>
              {existing ? "Reschedule publication" : "Schedule publication"}
            </Button>
            <Button variant="secondary" block onClick={() => setChoice(null)} disabled={save.isPending}>
              Choose another time
            </Button>
          </div>
        }
      >
        <div className="stack gap-12" data-testid="auto-confirm">
          <dl className="kv" style={{ margin: 0 }}>
            <div>
              <dt>Destination</dt>
              <dd>{p.account_name ?? "Your configured Instagram account"}</dd>
            </div>
            <div>
              <dt>Publishes</dt>
              <dd>
                {dateTime(p.at)} · {relative(p.at)}
              </dd>
            </div>
          </dl>
          <div>
            <span className="section-label" style={{ margin: "0 4px 6px", display: "block" }}>
              Caption
            </span>
            <div className="card card-pad pre small" style={{ maxHeight: 160, overflowY: "auto" }}>
              {p.caption || <span className="faint">No caption</span>}
            </div>
          </div>
          <p className="faint tiny" style={{ margin: "0 4px" }}>
            RepostKit will publish this video to Instagram at that time without asking again. Until publishing starts you can edit the caption, reschedule, pause or cancel it from the queue. RepostKit must be running on your computer at that time. Times are in {timezone.replace(/_/g, " ")}.
          </p>
        </div>
      </SheetFrame>
    );
  }

  return (
    <SheetFrame title={existing ? "Reschedule publication" : "Automatically publish"} onClose={close}>
      <p className="muted small" style={{ margin: "0 4px 14px" }}>
        Choose when RepostKit should publish this video to Instagram by itself. You'll confirm on the next step.
        {existing && (
          <>
            {" "}
            Currently: <b>{dateTime(existing.scheduled_at)}</b>.
          </>
        )}
      </p>
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
        {QUICK.map((qk) => (
          <Button key={qk.label} variant="secondary" disabled={!!loading} loading={loading === qk.label} onClick={() => pick(qk.label, qk.body)}>
            {qk.label}
          </Button>
        ))}
      </div>
      <h3 className="section-label" style={{ marginTop: 20 }}>
        Pick a date and time
      </h3>
      <div className="row gap-8">
        <input type="datetime-local" className="input grow" value={custom} onChange={(e) => setCustom(e.target.value)} aria-label="Publication date and time" />
        <Button variant="primary" disabled={!custom || !!loading} loading={loading === "custom"} onClick={() => pick("custom", { text: custom.replace("T", " ") })}>
          Next
        </Button>
      </div>
      <p className="faint tiny" style={{ margin: "8px 4px 0" }}>
        Calendar times are in {timezone.replace(/_/g, " ")}. Relative choices count real elapsed time.
      </p>
    </SheetFrame>
  );
}

export function useAutoSchedule() {
  const nav = useNav();
  return (id: number, existing: AutoSchedule | null, timezone: string) =>
    nav.openSheet((close) => <AutoScheduleSheet id={id} existing={existing} timezone={timezone} close={close} />);
}

/** "Schedule" asks which kind: a reminder (never publishes) or automatic publication. */
export function useScheduleChooser() {
  const menu = useMenu();
  const remind = useSchedule();
  const auto = useAutoSchedule();
  return (item: { id: number; scheduled_at: string | null; auto?: AutoSchedule | null }, timezone: string, canAuto: boolean) => {
    if (!canAuto) return remind(item.id, item.scheduled_at, timezone);
    menu("Schedule", [
      {
        label: item.scheduled_at ? "Change reminder" : "Remind me",
        sub: "A Telegram reminder only — nothing is published",
        icon: Bell,
        onSelect: () => remind(item.id, item.scheduled_at, timezone),
      },
      {
        label: item.auto?.can_reschedule ? "Change automatic publication" : "Automatically publish",
        sub: "RepostKit publishes it to Instagram at the chosen time",
        icon: Bot,
        onSelect: () => auto(item.id, item.auto?.can_reschedule ? item.auto : null, timezone),
      },
    ]);
  };
}

/** Contextual actions for a video with an automatic schedule (queue menu, video page). */
export function useAutoActions(timezone: string) {
  const auto = useAutoSchedule();
  const publish = usePublishSheet();
  const editCaption = useCaptionEditor();
  const confirm = useConfirm();
  const toast = useToast();
  const nav = useNav();
  const qc = useQueryClient();
  const action = useMediaAction();
  const m = useAutomationMutation(({ path, method }: { path: string; method: "post" | "delete" }) => (method === "delete" ? del<MediaDetail>(path) : post<MediaDetail>(path)));
  const run = (path: string, method: "post" | "delete", done: string) =>
    m.mutate({ path, method }, { onSuccess: () => toast.success(done), onError: (e) => toast.error(errorMessage(e)) });

  const openCaption = async (id: number) => {
    try {
      const d = await qc.fetchQuery({ queryKey: keys.detail(id), queryFn: () => get<MediaDetail>(`api/media/${id}`) });
      editCaption(d);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  return (item: { id: number; auto?: AutoSchedule | null }, opts: { includeView?: boolean } = {}): MenuItemSpec[] => {
    const a = item.auto;
    if (!a || !a.is_open) return [];
    return [
      { label: "Edit caption", icon: Pencil, onSelect: () => void openCaption(item.id), hidden: a.irreversible },
      { label: "Reschedule", icon: CalendarClock, onSelect: () => auto(item.id, a, timezone), hidden: !a.can_reschedule },
      { label: "Publish now", sub: "Publishes immediately (you'll confirm)", icon: Send, onSelect: () => publish(item.id), hidden: !a.can_cancel },
      { label: "Pause publication", icon: Pause, onSelect: () => run(`api/schedules/${a.id}/pause`, "post", "Publication paused"), hidden: !a.can_pause },
      { label: "Resume publication", icon: Play, onSelect: () => run(`api/schedules/${a.id}/resume`, "post", "Publication resumed"), hidden: !a.can_resume },
      {
        label: "Cancel automatic publication",
        sub: "The video, caption and favourites are kept",
        icon: CalendarX2,
        onSelect: async () => {
          const ok = await confirm({
            title: "Cancel automatic publication?",
            text: "This video won't be published automatically. It stays in your queue with its caption — you can still publish it yourself.",
            confirm: "Cancel publication",
            danger: true,
          });
          if (ok) run(`api/schedules/${a.id}`, "delete", "Automatic publication canceled");
        },
        hidden: !a.can_cancel,
      },
      {
        label: "Return to manual review",
        sub: "Cancels the schedule and moves it back to Review",
        icon: Undo2,
        onSelect: () =>
          action.mutate(
            { id: item.id, action: "to_review" },
            { onSuccess: () => toast.success("Back in manual review"), onError: (e) => toast.error(errorMessage(e)) },
          ),
        hidden: !a.can_cancel,
      },
      { label: "View video", icon: Eye, onSelect: () => nav.push({ name: "media", id: item.id }), hidden: !opts.includeView },
    ];
  };
}

/** Compact automatic-publication card for the video page. */
export function AutoCard({ auto, onOpen }: { auto: AutoSchedule; onOpen: () => void }) {
  return (
    <button type="button" className="card next-up" style={{ marginTop: 12 }} onClick={onOpen} data-testid="auto-card">
      <span className="stat-ico" style={{ background: "var(--accent-soft)", color: "var(--accent-text)", width: 38, height: 38, borderRadius: 11 }}>
        {auto.display === "publishing" ? <Spinner /> : <Bot size={19} />}
      </span>
      <span className="grow" style={{ minWidth: 0 }}>
        <span className="row gap-8" style={{ flexWrap: "wrap" }}>
          <span className="strong">{dateTime(auto.scheduled_at)}</span>
          <AutoPill display={auto.display} label={auto.display_label} />
        </span>
        <span className="muted small" style={{ display: "block" }}>
          {autoWhen(auto)}
        </span>
      </span>
    </button>
  );
}
