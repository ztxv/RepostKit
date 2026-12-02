import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  ArrowDownToLine,
  ArrowUpToLine,
  CalendarClock,
  ChevronDown,
  ChevronUp,
  GripVertical,
  ListMinus,
  ListOrdered,
  MoreVertical,
  Plus,
} from "lucide-react";
import { useMemo, useRef, useState } from "react";
import { Thumb } from "../components/media";
import { useSchedule } from "../components/schedule";
import { useMenu } from "../components/sheet";
import { Button, EmptyState, ErrorState, IconButton, ListSkeleton, Screen, Section, Segmented } from "../components/ui";
import { errorMessage, post } from "../lib/api";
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
  const scheduledCount = items.filter((i) => i.scheduled_at).length;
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
      <div className="section">
        {q.isPending ? (
          <ListSkeleton />
        ) : q.isError ? (
          <ErrorState error={q.error} onRetry={() => q.refetch()} />
        ) : items.length === 0 ? (
          <EmptyState
            icon={ListOrdered}
            title="The queue is empty"
            text="Queue approved videos from the Library to plan what to post next. RepostKit reminds you — it never posts on its own."
            action={
              <Button variant="primary" icon={Plus} onClick={() => nav.switchTab("library")}>
                Go to Library
              </Button>
            }
          />
        ) : view === "order" ? (
          <OrderList data={q.data!} timezone={boot.settings.timezone} />
        ) : (
          <Upcoming items={items} timezone={boot.settings.timezone} />
        )}
      </div>
      {items.length > 0 && (
        <p className="faint tiny" style={{ textAlign: "center", padding: "14px 24px 0" }}>
          {plural(items.length, "video")} queued · reminders use {boot.settings.timezone.replace(/_/g, " ")}
        </p>
      )}
    </Screen>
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

function OrderList({ data, timezone }: { data: QueueData; timezone: string }) {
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
  style,
  dragging,
  onMove,
  handle,
}: {
  item: QueueItem;
  index: number;
  count: number;
  timezone: string;
  style?: React.CSSProperties;
  dragging?: boolean;
  onMove: (toIndex: number) => void;
  handle?: React.ReactNode;
}) {
  const nav = useNav();
  const menu = useMenu();
  const schedule = useSchedule();
  const action = useMediaAction();
  const toast = useToast();
  const name = item.creator ? `@${item.creator}` : item.platform_name;
  const openMenu = () =>
    menu(name, [
      { label: item.scheduled_at ? "Change schedule" : "Schedule reminder", icon: CalendarClock, onSelect: () => schedule(item.id, item.scheduled_at, timezone) },
      { label: "Move up", icon: ChevronUp, onSelect: () => onMove(index - 1), hidden: index === 0 },
      { label: "Move down", icon: ChevronDown, onSelect: () => onMove(index + 1), hidden: index === count - 1 },
      { label: "Move to top", icon: ArrowUpToLine, onSelect: () => onMove(0), hidden: index === 0 },
      { label: "Move to end", icon: ArrowDownToLine, onSelect: () => onMove(count - 1), hidden: index === count - 1 },
      {
        label: "Remove from queue",
        sub: "The video stays in your library as approved",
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
          <span className={`when${item.scheduled_at ? "" : " none"}`}>
            <CalendarClock size={13} aria-hidden />
            {item.scheduled_at ? `${dayLabel(item.scheduled_at)}, ${timeOnly(item.scheduled_at)}` : "Not scheduled"}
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

function Upcoming({ items, timezone }: { items: QueueItem[]; timezone: string }) {
  const nav = useNav();
  const schedule = useSchedule();
  const groups = useMemo(() => {
    const scheduled = items.filter((i) => i.scheduled_at).sort((a, b) => (a.scheduled_at! < b.scheduled_at! ? -1 : 1));
    const map = new Map<string, QueueItem[]>();
    for (const it of scheduled) {
      const k = dayKey(it.scheduled_at);
      map.set(k, [...(map.get(k) ?? []), it]);
    }
    return [...map.values()];
  }, [items]);
  const unscheduled = items.filter((i) => !i.scheduled_at);
  return (
    <>
      {groups.length === 0 && (
        <EmptyState icon={CalendarClock} title="Nothing scheduled" text="Schedule a queued video to get a Telegram reminder when it's time to post it." />
      )}
      {groups.map((g) => (
        <div key={dayKey(g[0].scheduled_at)}>
          <h3 className="day-head">{dayLabel(g[0].scheduled_at)}</h3>
          <div className="card" style={{ padding: "0 12px" }}>
            {g.map((it) => (
              <button key={it.id} type="button" className="job" onClick={() => nav.push({ name: "media", id: it.id })}>
                <span className="num strong" style={{ width: 48, flex: "none", fontSize: 14 }}>
                  {timeOnly(it.scheduled_at)}
                </span>
                <span className="grow" style={{ minWidth: 0 }}>
                  <span className="strong ellipsis" style={{ display: "block", fontSize: 14.5 }}>
                    {it.creator ? `@${it.creator}` : it.platform_name}
                  </span>
                  <span className="muted small ellipsis" style={{ display: "block" }}>
                    {it.caption || "No caption"}
                  </span>
                  <span className="faint tiny">{relative(it.scheduled_at)} · #{it.queue_position} in queue</span>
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
                    #{it.queue_position} · {it.creator ? `@${it.creator}` : it.platform_name}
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
