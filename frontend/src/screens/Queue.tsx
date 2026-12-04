import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  ArrowDownToLine,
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
  return (
    <Screen title="Queue" large enter={enter} noBack>
      <div className="section" style={{ paddingTop: 0 }}>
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
          <Upcoming items={items} timezone={boot.settings.timezone} />
        )}
      </div>
      {items.length > 0 && (
        <p className="faint tiny" style={{ textAlign: "center", padding: "14px 24px 0" }}>
          {plural(items.length, "video")} queued · times in {boot.settings.timezone.replace(/_/g, " ")}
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
    <div className={`qrow${dragging ? " dragging" : ""}`} style={style} role="listitem">
      {handle}
      <button type="button" className="row gap-12 grow" style={{ textAlign: "left", minWidth: 0 }} onClick={() => nav.push({ name: "media", id: item.id })} aria-label={`Position ${index + 1}: ${name}`}>
        <Thumb item={item}>
          <span className="qpos-badge num" aria-hidden>
            {index + 1}
          </span>
        </Thumb>
        <span className="grow" style={{ minWidth: 0 }}>
          <span className="strong ellipsis" style={{ display: "block", fontSize: 14.5 }}>
            {name}
          </span>
          <span className="muted small clamp-2">
            {item.caption || "No caption"}
          </span>
          {a ? (
            <span className="when" data-testid="auto-when">
              <Bot size={13} aria-hidden />
              {dayLabel(a.scheduled_at)}, {timeOnly(a.scheduled_at)}
              <span className="faint"> · {a.display === "publishing" ? "now" : relative(a.scheduled_at)}</span>
            </span>
          ) : (
            <span className={`when${item.scheduled_at ? "" : " none"}`}>
              <CalendarClock size={13} aria-hidden />
              {item.scheduled_at ? `Reminder · ${dayLabel(item.scheduled_at)}, ${timeOnly(item.scheduled_at)}` : "Manual review · not scheduled"}
            </span>
          )}
          {a && (
            <span className="row gap-4" style={{ marginTop: 4, flexWrap: "wrap" }}>
              <AutoPill display={a.display} label={a.display_label} />
              {a.attention && <span className="faint tiny">{a.attention}</span>}
            </span>
          )}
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

function Upcoming({ items, timezone }: { items: QueueItem[]; timezone: string }) {
  const nav = useNav();
  const schedule = useSchedule();
  const groups = useMemo(() => {
    const scheduled = items.filter((i) => whenOf(i)).sort((a, b) => (whenOf(a)! < whenOf(b)! ? -1 : 1));
    const map = new Map<string, QueueItem[]>();
    for (const it of scheduled) {
      const k = dayKey(whenOf(it));
      map.set(k, [...(map.get(k) ?? []), it]);
    }
    return [...map.values()];
  }, [items]);
  const unscheduled = items.filter((i) => !whenOf(i));
  return (
    <>
      {groups.length === 0 && (
        <EmptyState icon={CalendarClock} title="Nothing scheduled" text="Schedule a queued video for a Telegram reminder, or authorize RepostKit to publish it automatically." />
      )}
      {groups.map((g) => (
        <div key={dayKey(whenOf(g[0]))}>
          <h3 className="day-head">{dayLabel(whenOf(g[0]))}</h3>
          <div className="card" style={{ padding: "0 12px" }}>
            {g.map((it) => (
              <button key={it.id} type="button" className="job" onClick={() => nav.push({ name: "media", id: it.id })}>
                <span className="num strong" style={{ width: 48, flex: "none", fontSize: 14 }}>
                  {timeOnly(whenOf(it))}
                </span>
                <span className="grow" style={{ minWidth: 0 }}>
                  <span className="strong ellipsis" style={{ display: "block", fontSize: 14.5 }}>
                    {it.creator_handle ?? it.platform_name}
                  </span>
                  <span className="muted small ellipsis" style={{ display: "block" }}>
                    {it.caption || "No caption"}
                  </span>
                  <span className="faint tiny">
                    {it.auto?.is_open ? <AutoPill display={it.auto.display} label={it.auto.display_label} /> : "🔔 Reminder"} · {relative(whenOf(it))} · #{it.queue_position} in queue
                  </span>
                </span>
              </button>
            ))}
          </div>
        </div>
      ))}
      {unscheduled.length > 0 && (
        <Section title={`Not scheduled · ${unscheduled.length}`} className="no-pad">
          <div className="card" style={{ padding: "0 12px" }}>
            {unscheduled.map((it) => (
              <div key={it.id} className="job" style={{ alignItems: "center" }}>
                <span className="grow" style={{ minWidth: 0 }}>
                  <span className="strong ellipsis" style={{ display: "block", fontSize: 14.5 }}>
                    #{it.queue_position} · {it.creator_handle ?? it.platform_name}
                  </span>
                  <span className="muted small ellipsis" style={{ display: "block" }}>
                    {it.caption || "No caption"}
                  </span>
                </span>
                <Button size="sm" variant="tonal" icon={CalendarClock} onClick={() => schedule(it.id, null, timezone)}>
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
