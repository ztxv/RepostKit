// Weekly publishing timeline (V2.5): a read-only *view* of the existing schedules.
// It never creates or changes anything; entries come from the queue (automatic
// publications and reminders) and from the library's published videos.

import { dayKey } from "./format.ts";
import type { MediaSummary, QueueItem } from "./types.ts";

export type EntryKind = "auto" | "reminder" | "published";

export interface TimelineEntry {
  key: string;
  kind: EntryKind;
  at: string;
  item: MediaSummary;
  /** Automatic publication state ("scheduled", "paused", "attention"…), when kind is "auto". */
  display?: string;
  label: string;
}

/** Group schedule entries by calendar day (owner's timezone), each day sorted by time. */
export function buildTimeline(queue: QueueItem[], published: MediaSummary[] = []): Map<string, TimelineEntry[]> {
  const entries: TimelineEntry[] = [];
  for (const it of queue) {
    if (it.auto?.is_open) {
      entries.push({ key: `a${it.auto.id}`, kind: "auto", at: it.auto.scheduled_at, item: it, display: it.auto.display, label: it.auto.display_label });
    }
    if (it.scheduled_at) entries.push({ key: `r${it.id}`, kind: "reminder", at: it.scheduled_at, item: it, label: "Reminder" });
  }
  const seen = new Set<number>();
  for (const it of published) {
    if (!it.published_at || seen.has(it.id)) continue;
    seen.add(it.id);
    entries.push({ key: `p${it.id}`, kind: "published", at: it.published_at, item: it, label: "Published" });
  }
  entries.sort((a, b) => (a.at < b.at ? -1 : a.at > b.at ? 1 : 0));
  const days = new Map<string, TimelineEntry[]>();
  for (const e of entries) {
    const k = dayKey(e.at);
    if (!k) continue;
    const list = days.get(k);
    if (list) list.push(e);
    else days.set(k, [e]);
  }
  return days;
}

/** Per-kind counts for one day, for the compact day cells. */
export function dayCounts(list: TimelineEntry[] | undefined): Record<EntryKind, number> {
  const c: Record<EntryKind, number> = { auto: 0, reminder: 0, published: 0 };
  for (const e of list ?? []) c[e.kind]++;
  return c;
}
