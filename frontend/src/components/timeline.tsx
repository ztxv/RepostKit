import { Bell, Bot, Check, ChevronLeft, ChevronRight } from "lucide-react";
import { useMemo, useState } from "react";
import { displayTimezone, keyParts, timeOnly, todayKey, weekKeys, weekRangeLabel, zoneCity } from "../lib/format";
import { useNow } from "../lib/hooks";
import { useNav } from "../lib/nav";
import { useLibrary, useQueue } from "../lib/queries";
import { haptic } from "../lib/telegram";
import { buildTimeline, dayCounts, type EntryKind, type TimelineEntry } from "../lib/timeline";
import { IconButton } from "./ui";

const KIND: Record<EntryKind, { label: string; icon: typeof Bot }> = {
  auto: { label: "Automatic", icon: Bot },
  reminder: { label: "Reminder", icon: Bell },
  published: { label: "Published", icon: Check },
};

const PUBLISHED = { status: "published", platform: "all", q: "", sort: "new" as const };

/**
 * A week of real schedule data in the owner's timezone: automatic publications,
 * reminders and completed publications. Selecting a day reveals its items.
 */
export function WeekTimeline() {
  const nav = useNav();
  const queue = useQueue();
  const published = useLibrary(PUBLISHED);
  const now = useNow(60_000);
  const [offset, setOffset] = useState(0);
  const [picked, setPicked] = useState<string | null>(null);
  const today = todayKey(now);
  const keys = weekKeys(today, offset);
  const days = useMemo(
    () => buildTimeline(queue.data?.items ?? [], published.data?.pages.flatMap((p) => p.items) ?? []),
    [queue.data, published.data],
  );
  const selected = picked && keys.includes(picked) ? picked : keys.includes(today) ? today : (keys.find((k) => days.has(k)) ?? keys[0]);
  const list = days.get(selected) ?? [];
  const sp = keyParts(selected);
  const weekTotal = keys.reduce((n, k) => n + (days.get(k)?.filter((e) => e.kind !== "published").length ?? 0), 0);
  const shift = (n: number) => {
    haptic.select();
    setOffset((o) => o + n);
    setPicked(null);
  };
  return (
    <section className="panel timeline" aria-labelledby="tl-title">
      <div className="panel-head">
        <div style={{ minWidth: 0 }}>
          <h2 className="section-title" id="tl-title">
            {offset === 0 ? "This week" : offset === 1 ? "Next week" : offset === -1 ? "Last week" : "Week"}
          </h2>
          <div className="faint tiny">
            {weekRangeLabel(keys)} · {weekTotal ? `${weekTotal} scheduled` : "nothing scheduled"} · {zoneCity(displayTimezone())}
          </div>
        </div>
        <div className="row gap-4" style={{ flex: "none" }}>
          {offset !== 0 && (
            <button type="button" className="link-btn" onClick={() => shift(-offset)}>
              Today
            </button>
          )}
          <IconButton icon={ChevronLeft} size="sm" label="Previous week" onClick={() => shift(-1)} />
          <IconButton icon={ChevronRight} size="sm" label="Next week" onClick={() => shift(1)} />
        </div>
      </div>
      <div className="week" role="tablist" aria-label="Days of the week">
        {keys.map((k) => {
          const p = keyParts(k);
          const c = dayCounts(days.get(k));
          const parts = [c.auto && `${c.auto} automatic`, c.reminder && `${c.reminder} reminder${c.reminder > 1 ? "s" : ""}`, c.published && `${c.published} published`].filter(Boolean);
          return (
            <button
              key={k}
              type="button"
              role="tab"
              aria-selected={k === selected}
              aria-label={`${p.weekday} ${p.month} ${p.day}${k === today ? ", today" : ""}: ${parts.length ? parts.join(", ") : "nothing scheduled"}`}
              className={`day${k === today ? " today" : ""}${k < today ? " past" : ""}`}
              onClick={() => {
                haptic.select();
                setPicked(k);
              }}
            >
              <span className="day-wd">{p.weekday}</span>
              <span className="day-num num">{p.day}</span>
              <span className="day-marks" aria-hidden>
                {(["auto", "reminder", "published"] as EntryKind[]).map((kind) => {
                  if (!c[kind]) return null;
                  const Icon = KIND[kind].icon;
                  return (
                    <span key={kind} className={`mk ${kind}`}>
                      <Icon size={10} strokeWidth={2.6} />
                      {c[kind] > 1 && <b className="num">{c[kind]}</b>}
                    </span>
                  );
                })}
              </span>
            </button>
          );
        })}
      </div>
      <div className="day-list" role="tabpanel" aria-label={`${sp.weekday} ${sp.month} ${sp.day}`}>
        {list.length === 0 ? (
          <p className="day-empty">
            Nothing on {sp.weekday}, {sp.month} {sp.day}.
          </p>
        ) : (
          list.map((e) => <Row key={e.key} e={e} onOpen={() => nav.push({ name: "media", id: e.item.id })} />)
        )}
      </div>
    </section>
  );
}

function Row({ e, onOpen }: { e: TimelineEntry; onOpen: () => void }) {
  const K = KIND[e.kind];
  const held = e.kind === "auto" && e.display && e.display !== "scheduled" && e.display !== "publishing";
  return (
    <button type="button" className="tl-row" onClick={onOpen}>
      <span className="time">{timeOnly(e.at)}</span>
      <span className={`tl-kind ${e.kind}${held ? " held" : ""}`}>
        <K.icon size={12} strokeWidth={2.4} aria-hidden />
        {held ? e.label : K.label}
      </span>
      <span className="tl-text">
        <b>{e.item.creator_handle ?? e.item.platform_name}</b>
        <span className="muted"> {e.item.caption || "No caption"}</span>
      </span>
    </button>
  );
}
