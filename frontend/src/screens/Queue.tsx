import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowDownToLine,
  Bell,
  ArrowUpToLine,
  Bot,
  CalendarClock,
  ChevronDown,
  ChevronUp,
  GripVertical,
  ListMinus,
  ListOrdered,
  MoreVertical,
  Pause,
  Play,
  Plus,
} from "lucide-react";
import { useMemo, useRef, useState } from "react";
import { AutoPill, useAutoActions, useScheduleChooser } from "../components/autopublish";
import { Thumb } from "../components/media";
import { useSchedule } from "../components/schedule";
import { useMenu } from "../components/sheet";
import { Button, EmptyState, ErrorState, IconButton, ListSkeleton, Screen, Section, Segmented } from "../components/ui";
import { errorMessage, post } from "../lib/api";
import { useAutomationMutation } from "../lib/queries";
import { dayKey, dayLabel, plural, relative, timeOnly } from "../lib/format";
import { useNav } from "../lib/nav";
import { invalidateMedia, keys, useMediaAction, useQueue } from "../lib/queries";
import { haptic } from "../lib/telegram";
import { useToast } from "../lib/toast";
import type { Bootstrap, QueueData, QueueItem } from "../lib/types";

export function Queue({ boot, enter }: { boot: Bootstrap; enter?: string }) {
  const q = useQueue();
  const [view, setView] = useState<"order" | "upcoming">("order");
  const nav = useNav();
  const items = q.data?.items ?? [];
  const scheduledCount = items.filter((i) => whenOf(i)).length;
  const auto = q.data?.automation;
  const autoCount = items.filter((i) => i.auto?.is_open).length;
  const reminderCount = items.filter((i) => !i.auto?.is_open && i.scheduled_at).length;
  return (
    <Screen title="Queue" large enter={enter} noBack wide>
      {items.length > 0 && (
        <div className="section queue-summary" aria-label="Queue summary">
          <span className="qs-item">
            <b className="num">{items.length}</b> queued
          </span>
          <span className="qs-item">
            <Bot size={13} aria-hidden /> <b className="num">{autoCount}</b> automatic
          </span>
          <span className="qs-item">
            <Bell size={13} aria-hidden /> <b className="num">{reminderCount}</b> {reminderCount === 1 ? "reminder" : "reminders"}
          </span>
          <span className="qs-item faint">
            <b className="num">{items.length - scheduledCount}</b> not scheduled
          </span>
          {auto && (
            <button type="button" className="qs-mode" onClick={() => nav.push({ name: "automation" })}>
              {auto.paused ? "Automation paused" : auto.mode === "manual" ? "Manual review" : "Automation on"}
            </button>
          )}
        </div>
      )}
      <div className="section queue-views" style={{ paddingTop: 0 }}>
        <Segmented
          label="Queue view"
          value={view}
          onChange={setView}
          options={[
            { value: "order", label: "Order", icon: ListOrdered },
            { value: "upcoming", label: `Schedule${scheduledCount ? ` · ${scheduledCount}` : ""}`, icon: CalendarClock },
          ]}
        />
      </div>
      {auto?.paused && <PausedBanner />}
      <div className="section">
        {q.isPending ? (
          <ListSkeleton />
        ) : q.isError ? (
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        ) : items.length === 0 ? (
          <EmptyState
            icon={ListOrdered}
            title="The queue is empty"
            text="Queue approved videos from the Library to plan what to post next. Reminders only notify you — RepostKit publishes automatically only what you authorize."
            action={
              <Button variant="primary" icon={Plus} onClick={() => nav.switchTab("library")}>
                Go to Library
              </Button>
            }
          />
        ) : view === "order" ? (
          <OrderList data={q.data!} timezone={boot.settings.timezone} canAuto={!!auto?.instagram_configured} />
        ) : (
          <Upcoming items={items} timezone={boot.settings.timezone} globalPause={!!auto?.paused} />
        )}
      </div>
      {items.length > 0 && (
        <p className="faint tiny" style={{ textAlign: "center", padding: "14px 24px 0" }}>
          {plural(items.length, "video")} queued · times in {boot.settings.timezone.replace(/_/g, " ")} · reminders only notify you; automatic items publish at their time
        </p>
      )}
    </Screen>
  );
}

/** When this item is next due: its automatic publication, else its reminder. */
function whenOf(i: QueueItem): string | null {
  return i.auto?.is_open ? i.auto.scheduled_at : i.scheduled_at;
}

/** Global pause is on: say so where scheduled items are listed, with the master control. */
export function PausedBanner() {
  const toast = useToast();
  const resume = useAutomationMutation(() => post("api/automation/resume"));
  return (
    <div className="section" style={{ paddingTop: 0 }}>
      <div className="banner warn row gap-8" role="status" data-testid="auto-paused-banner">
        <Pause size={16} aria-hidden />
        <span className="grow small">Automatic publishing is paused. Scheduled videos keep their times but won't publish.</span>
        <Button
          size="sm"
          variant="tonal"
          icon={Play}
          loading={resume.isPending}
          onClick={() =>
            resume.mutate(undefined, {
              onSuccess: (d) => {
                const n = (d as { result?: { overdue?: number } }).result?.overdue ?? 0;
                toast.success(n ? `Resumed · ${plural(n, "overdue publication")}` : "Automatic publishing resumed");
              },
              onError: (e) => toast.error(errorMessage(e)),
            })
          }
        >
          Resume
        </Button>
      </div>
    </div>
  );
}

function useMove() {
  const qc = useQueryClient();
  const toast = useToast();
  return useMutation({
    mutationFn: ({ id, to, expected }: { id: number; to: number; expected: number }) => post(`api/queue/${id}/move`, { to, expected }),
    onMutate: async ({ id, to }) => {
      await qc.cancelQueries({ queryKey: keys.queue });
      const prev = qc.getQueryData<QueueData>(keys.queue);
      if (prev) {
        const list = [...prev.items];
        const from = list.findIndex((i) => i.id === id);
        if (from >= 0) {
          const [it] = list.splice(from, 1);
          list.splice(Math.max(0, Math.min(list.length, to - 1)), 0, it);
          qc.setQueryData(keys.queue, { ...prev, items: list.map((i, n) => ({ ...i, queue_position: n + 1 })) });
        }
      }
      return { prev };
    },
    onError: (e, _v, ctx) => {
      if (ctx?.prev) qc.setQueryData(keys.queue, ctx.prev);
      toast.error(errorMessage(e));
    },
    onSettled: () => invalidateMedia(qc),
  });
}

function OrderList({ data, timezone, canAuto }: { data: QueueData; timezone: string; canAuto: boolean }) {
  const move = useMove();
  const items = data.items;
  const listRef = useRef<HTMLDivElement>(null);
  const [drag, setDrag] = useState<{ id: number; from: number; dy: number; over: number; h: number } | null>(null);
  const startY = useRef(0);

  const doMove = (item: QueueItem, toIndex: number) => {
    const from = items.findIndex((i) => i.id === item.id);
    if (toIndex === from || toIndex < 0 || toIndex >= items.length) return;
    haptic.select();
    move.mutate({ id: item.id, to: toIndex + 1, expected: item.queue_position ?? from + 1 });
  };

  const onHandleDown = (e: React.PointerEvent, item: QueueItem, index: number) => {
    const row = (e.currentTarget as HTMLElement).closest(".qrow") as HTMLElement | null;
    if (!row) return;
    e.preventDefault();
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
    startY.current = e.clientY;
    haptic.tap("medium");
    setDrag({ id: item.id, from: index, dy: 0, over: index, h: row.getBoundingClientRect().height });
  };
  const onHandleMove = (e: React.PointerEvent) => {
    if (!drag) return;
    const dy = e.clientY - startY.current;
    const over = Math.max(0, Math.min(items.length - 1, drag.from + Math.round(dy / drag.h)));
    if (over !== drag.over) haptic.select();
    setDrag({ ...drag, dy, over });
  };
  const onHandleUp = () => {
    if (!drag) return;
    const item = items[drag.from];
    const to = drag.over;
    setDrag(null);
    if (item && to !== drag.from) doMove(item, to);
  };

  return (
    <div ref={listRef} role="list" aria-label="Queue order">
      {items.map((item, index) => {
        let shift = 0;
        if (drag && item.id !== drag.id) {
          if (drag.from < drag.over && index > drag.from && index <= drag.over) shift = -drag.h;
          if (drag.from > drag.over && index < drag.from && index >= drag.over) shift = drag.h;
        }
        const dragging = drag?.id === item.id;
        return (
          <QueueRow
            key={item.id}
            item={item}
            index={index}
            count={items.length}
            timezone={timezone}
            canAuto={canAuto}
            style={dragging ? { transform: `translateY(${drag!.dy}px)` } : shift ? { transform: `translateY(${shift}px)` } : undefined}
            dragging={dragging}
            onMove={(to) => doMove(item, to)}
            handle={
              <span
                className="drag-handle"
                aria-hidden
                onPointerDown={(e) => onHandleDown(e, item, index)}
                onPointerMove={onHandleMove}
                onPointerUp={onHandleUp}
                onPointerCancel={() => setDrag(null)}
              >
                <GripVertical size={18} />
              </span>
            }
          />
        );
      })}
    </div>
  );
}

function QueueRow({
  item,
  index,
  count,
  timezone,
  canAuto,
  style,
  dragging,
  onMove,
  handle,
}: {
  item: QueueItem;
  index: number;
  count: number;
  timezone: string;
  canAuto: boolean;
  style?: React.CSSProperties;
  dragging?: boolean;
  onMove: (toIndex: number) => void;
  handle?: React.ReactNode;
}) {
  const nav = useNav();
  const menu = useMenu();
  const chooser = useScheduleChooser();
  const autoActions = useAutoActions(timezone);
  const action = useMediaAction();
  const toast = useToast();
  const name = item.creator_handle ?? item.platform_name;
  const a = item.auto?.is_open ? item.auto : null;
  const openMenu = () =>
    menu(name, [
      { label: "Schedule…", sub: "Reminder or automatic publication", icon: CalendarClock, onSelect: () => chooser(item, timezone, canAuto && (!a || a.can_reschedule)), hidden: !!a && !a.can_reschedule },
      ...autoActions(item),
      { label: "Move up", icon: ChevronUp, onSelect: () => onMove(index - 1), hidden: index === 0 },
      { label: "Move down", icon: ChevronDown, onSelect: () => onMove(index + 1), hidden: index === count - 1 },
      { label: "Move to top", icon: ArrowUpToLine, onSelect: () => onMove(0), hidden: index === 0 },
      { label: "Move to end", icon: ArrowDownToLine, onSelect: () => onMove(count - 1), hidden: index === count - 1 },
      {
        label: "Remove from queue",
        sub: a ? "Also cancels its automatic publication" : "The video stays in your library as approved",
        hidden: !!a?.irreversible,
        icon: ListMinus,
        onSelect: () =>
          action.mutate(
            { id: item.id, action: "unqueue" },
            {
              onSuccess: () => toast.success("Removed from the queue"),
              onError: (e) => toast.error(errorMessage(e)),
            },
          ),
      },
    ]);
  return (
    <div className={`qrow${dragging ? " dragging" : ""}${a ? ` kind-auto disp-${a.display}` : item.scheduled_at ? " kind-reminder" : ""}`} style={style} role="listitem">
      {handle}
      <button type="button" className="qrow-main" onClick={() => nav.push({ name: "media", id: item.id })} aria-label={`Position ${index + 1}: ${name}`}>
        <Thumb item={item}>
          <span className="qpos-badge num" aria-hidden>
            {index + 1}
          </span>
        </Thumb>
        <span className="qrow-body">
          <span className="qrow-text">
            <span className="strong ellipsis" style={{ display: "block", fontSize: 14.5 }}>
              {name}
            </span>
            <span className="muted small clamp-2">{item.caption || "No caption"}</span>
          </span>
          <span className="qrow-sched">
            {a ? (
              <span className="when" data-testid="auto-when">
                <Bot size={13} aria-hidden />
                <span className="kind-word">Auto</span>
                <span className="time">
                  {dayLabel(a.scheduled_at)}, {timeOnly(a.scheduled_at)}
                </span>
                <span className="faint"> · {a.display === "publishing" ? "now" : relative(a.scheduled_at)}</span>
              </span>
            ) : (
              <span className={`when${item.scheduled_at ? " reminder" : " none"}`}>
                {item.scheduled_at ? <Bell size={13} aria-hidden /> : <CalendarClock size={13} aria-hidden />}
                {item.scheduled_at ? (
                  <>
                    <span className="kind-word">Reminder</span>
                    <span className="time">
                      {dayLabel(item.scheduled_at)}, {timeOnly(item.scheduled_at)}
                    </span>
                  </>
                ) : (
                  "Manual review · not scheduled"
                )}
              </span>
            )}
            {a && (
              <span className="row gap-4" style={{ marginTop: 4, flexWrap: "wrap" }}>
                <AutoPill display={a.display} label={a.display_label} />
                {a.attention && <span className="faint tiny">{a.attention}</span>}
              </span>
            )}
          </span>
        </span>
      </button>
      <div className="qmove">
        <IconButton icon={ChevronUp} label={`Move ${name} up`} size="sm" disabled={index === 0} onClick={() => onMove(index - 1)} />
        <IconButton icon={ChevronDown} label={`Move ${name} down`} size="sm" disabled={index === count - 1} onClick={() => onMove(index + 1)} />
      </div>
      <IconButton icon={MoreVertical} label={`More for ${name}`} size="sm" onClick={openMenu} />
    </div>
  );
}

type Group = { key: string; title: string; tone?: "warn" | "error"; items: QueueItem[] };

/**
 * The schedule as a chronological workspace. Grouping is presentation only: every item
 * keeps exactly the schedule it has (automatic publication first, else its reminder).
 */
function Upcoming({ items, timezone, globalPause }: { items: QueueItem[]; timezone: string; globalPause: boolean }) {
  const nav = useNav();
  const schedule = useSchedule();
  const groups = useMemo(() => {
    const attention: QueueItem[] = [];
    const paused: QueueItem[] = [];
    const byDay = new Map<string, QueueItem[]>();
    const scheduled = items.filter((i) => whenOf(i)).sort((a, b) => (whenOf(a)! < whenOf(b)! ? -1 : 1));
    for (const it of scheduled) {
      const d = it.auto?.is_open ? it.auto.display : null;
      if (d === "attention" || d === "failed") attention.push(it);
      else if (d === "paused") paused.push(it);
      else {
        const k = dayKey(whenOf(it));
        byDay.set(k, [...(byDay.get(k) ?? []), it]);
      }
    }
    const out: Group[] = [];
    if (attention.length) out.push({ key: "attention", title: "Needs attention", tone: "error", items: attention });
    if (paused.length) out.push({ key: "paused", title: "Paused", tone: "warn", items: paused });
    for (const [k, list] of byDay) out.push({ key: k, title: dayLabel(whenOf(list[0])), items: list });
    return out;
  }, [items]);
  const unscheduled = items.filter((i) => !whenOf(i));
  return (
    <>
      {groups.length === 0 && (
        <EmptyState icon={CalendarClock} title="Nothing scheduled" text="Schedule a queued video for a Telegram reminder, or authorize RepostKit to publish it automatically." />
      )}
      {groups.map((g) => (
        <div key={g.key} className={`sched-group${g.tone ? ` ${g.tone}` : ""}`}>
          <h3 className="day-head">
            {g.tone === "error" ? <AlertTriangle size={15} aria-hidden /> : g.tone === "warn" ? <Pause size={15} aria-hidden /> : null}
            {g.title}
            <span className="count num">{g.items.length}</span>
          </h3>
          <div className="card sched-list">
            {g.items.map((it) => {
              const auto = it.auto?.is_open ? it.auto : null;
              const at = whenOf(it);
              return (
                <button key={it.id} type="button" className={`sched-row${auto ? " auto" : " reminder"}`} onClick={() => nav.push({ name: "media", id: it.id })}>
                  <span className="sched-time">
                    <span className="time strong">{timeOnly(at)}</span>
                    {g.tone && <span className="faint tiny">{dayLabel(at)}</span>}
                  </span>
                  <span className={`kind-tag ${auto ? "auto" : "reminder"}${auto && (globalPause || auto.display !== "scheduled") ? " held" : ""}`}>
                    {auto ? <Bot size={12} aria-hidden /> : <Bell size={12} aria-hidden />}
                    {auto ? "Auto" : "Reminder"}
                  </span>
                  <span className="sched-body">
                    <span className="strong ellipsis" style={{ display: "block", fontSize: 14.5 }}>
                      {it.creator_handle ?? it.platform_name}
                    </span>
                    <span className="muted small ellipsis" style={{ display: "block" }}>
                      {it.caption || "No caption"}
                    </span>
                    <span className="faint tiny">
                      {auto ? <AutoPill display={auto.display} label={auto.display_label} /> : "Notifies you only"} · {relative(at)} · #{it.queue_position} in queue
                    </span>
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      ))}
      {unscheduled.length > 0 && (
        <Section title={`Not scheduled · ${unscheduled.length}`} className="no-pad">
          <div className="card sched-list">
            {unscheduled.map((it) => (
              <div key={it.id} className="sched-row" style={{ alignItems: "center" }}>
                <span className="sched-body">
                  <span className="strong ellipsis" style={{ display: "block", fontSize: 14.5 }}>
                    #{it.queue_position} · {it.creator_handle ?? it.platform_name}
                  </span>
                  <span className="muted small ellipsis" style={{ display: "block" }}>
                    {it.caption || "No caption"}
                  </span>
                </span>
                <Button size="sm" variant="secondary" icon={CalendarClock} onClick={() => schedule(it.id, null, timezone)}>
                  Schedule
                </Button>
              </div>
            ))}
          </div>
        </Section>
      )}
    </>
  );
}
