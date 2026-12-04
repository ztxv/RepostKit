import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Activity as ActivityIcon, CheckCheck, Download, Eraser, History, Plus, X } from "lucide-react";
import { useState } from "react";
import { useAddVideo } from "../components/AddVideo";
import { JobRow, useJobSheet } from "../components/jobs";
import { useConfirm } from "../components/sheet";
import { Button, EmptyState, ErrorState, IconButton, ListSkeleton, Screen, Section, Segmented } from "../components/ui";
import { del, errorMessage, get, post } from "../lib/api";
import { eventMeta } from "../components/events";
import { dateTime, dayKey, dayLabel, plural, relative, timeOnly } from "../lib/format";
import { useNav } from "../lib/nav";
import { keys, useActivity } from "../lib/queries";
import { useToast } from "../lib/toast";
import type { Activity as ActivityData, EventItem } from "../lib/types";

export function Activity({ enter }: { enter?: string }) {
  const [view, setView] = useState<"downloads" | "events">("downloads");
  const q = useActivity();
  const d = q.data;
  return (
    <Screen title="Activity" large enter={enter} noBack>
      <div className="section" style={{ paddingTop: 0 }}>
        <Segmented
          label="Activity view"
          value={view}
          onChange={setView}
          options={[
            { value: "downloads", label: d?.failed_count ? `Downloads · ${d.failed_count} failed` : "Downloads", icon: Download },
            { value: "events", label: "History", icon: History },
          ]}
        />
      </div>
      {q.isPending ? (
        <div className="section">
          <ListSkeleton thumb={false} />
        </div>
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : view === "downloads" ? (
        <Downloads d={d!} />
      ) : (
        <Events first={d!} />
      )}
    </Screen>
  );
}

/**
 * Activity housekeeping (V2.3). Dismissing only acknowledges failed/duplicate downloads, and
 * clearing only hides old entries: videos, captions, favourites, the queue, publications and
 * downloads in progress are never affected.
 */
function useActivityActions() {
  const qc = useQueryClient();
  const toast = useToast();
  const confirm = useConfirm();
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: keys.activity });
    void qc.invalidateQueries({ queryKey: keys.dashboard });
  };
  const dismissJob = useMutation({
    mutationFn: (id: number) => post(`api/jobs/${id}/dismiss`),
    onMutate: (id) => {
      // Immediate feedback: drop the row and update the counter before the server answers.
      const prev = qc.getQueryData<ActivityData>(keys.activity);
      if (prev) {
        const job = prev.recent.find((j) => j.id === id);
        qc.setQueryData<ActivityData>(keys.activity, {
          ...prev,
          recent: prev.recent.filter((j) => j.id !== id),
          failed_count: Math.max(0, prev.failed_count - (job?.status === "FAILED" ? 1 : 0)),
        });
      }
      return { prev };
    },
    onError: (e, _id, ctx) => {
      if (ctx?.prev) qc.setQueryData(keys.activity, ctx.prev);
      toast.error(errorMessage(e));
    },
    onSettled: refresh,
  });
  const dismissAll = useMutation({
    mutationFn: () => post<{ dismissed: number }>("api/activity/dismiss-all"),
    onSuccess: (r) => toast.success(r.dismissed ? `Dismissed ${plural(r.dismissed, "download")}` : "Nothing to dismiss"),
    onError: (e) => toast.error(errorMessage(e)),
    onSettled: refresh,
  });
  const clear = useMutation({
    mutationFn: () => post<{ dismissed: number }>("api/activity/clear"),
    onSuccess: () => toast.success("History cleared"),
    onError: (e) => toast.error(errorMessage(e)),
    onSettled: refresh,
  });
  const askDismissAll = async (count: number) => {
    if (
      await confirm({
        title: `Dismiss ${plural(count, "failed download")}?`,
        text: "They're marked as read and leave this list. Your videos and the queue aren't affected.",
        confirm: "Dismiss all",
      })
    )
      dismissAll.mutate();
  };
  const askClear = async (onDone?: () => void) => {
    if (
      await confirm({
        title: "Clear activity history?",
        text: "Hides finished downloads and history entries up to now, and dismisses failed downloads. Videos, captions, favourites, the queue, publications and downloads in progress are kept.",
        confirm: "Clear history",
        danger: true,
      })
    )
      clear.mutate(undefined, { onSuccess: () => onDone?.() });
  };
  return { dismissJob, dismissAll, clear, askDismissAll, askClear, refresh };
}

function ClearHistoryButton({ actions, onDone }: { actions: ReturnType<typeof useActivityActions>; onDone?: () => void }) {
  return (
    <div className="section">
      <Button variant="ghost" block icon={Eraser} loading={actions.clear.isPending} onClick={() => void actions.askClear(onDone)}>
        Clear history
      </Button>
    </div>
  );
}

function Downloads({ d }: { d: ActivityData }) {
  const openJob = useJobSheet();
  const add = useAddVideo();
  const actions = useActivityActions();
  const failed = d.recent.filter((j) => j.status === "FAILED");
  const others = d.recent.filter((j) => j.status !== "FAILED");
  if (!d.active.length && !d.recent.length)
    return (
      <EmptyState
        icon={ActivityIcon}
        title="No downloads yet"
        text="When you add a link, its progress shows up here. Downloads continue even if you close the app."
        action={
          <Button variant="primary" icon={Plus} onClick={() => add()}>
            Add video
          </Button>
        }
      />
    );
  return (
    <>
      {d.active.length > 0 && (
        <Section title="In progress">
          <div className="card" style={{ padding: "0 14px" }}>
            {d.active.map((j) => (
              <JobRow key={j.id} job={j} onOpen={() => openJob(j.id)} />
            ))}
          </div>
        </Section>
      )}
      {failed.length > 0 && (
        <Section
          title="Needs attention"
          action={
            <button type="button" className="link-btn" disabled={actions.dismissAll.isPending} onClick={() => void actions.askDismissAll(d.failed_count || failed.length)}>
              <CheckCheck size={15} style={{ verticalAlign: -2, marginRight: 4 }} aria-hidden />
              Dismiss all
            </button>
          }
        >
          <div className="card" style={{ padding: "0 14px" }}>
            {failed.map((j) => (
              <JobRow key={j.id} job={j} onOpen={() => openJob(j.id)} onDismiss={() => actions.dismissJob.mutate(j.id)} />
            ))}
          </div>
        </Section>
      )}
      {others.length > 0 && (
        <Section title="Recent">
          <div className="card" style={{ padding: "0 14px" }}>
            {others.map((j) => (
              <JobRow key={j.id} job={j} onOpen={() => openJob(j.id)} onDismiss={j.status === "DUPLICATE" ? () => actions.dismissJob.mutate(j.id) : undefined} />
            ))}
          </div>
        </Section>
      )}
      {d.recent.length > 0 && <ClearHistoryButton actions={actions} />}
    </>
  );
}

function Events({ first }: { first: ActivityData }) {
  const [page, setPage] = useState(0);
  const nav = useNav();
  const openJob = useJobSheet();
  const toast = useToast();
  const actions = useActivityActions();
  const [older, setOlder] = useState<EventItem[]>([]);
  const [removed, setRemoved] = useState<Set<number>>(() => new Set());
  const [moreAvailable, setMoreAvailable] = useState<boolean | null>(null);
  const [loading, setLoading] = useState(false);
  const seen = new Set(first.events.map((e) => e.id));
  const events = [...first.events, ...older.filter((e) => !seen.has(e.id))].filter((e) => !removed.has(e.id));
  const hasMore = moreAvailable ?? first.events_more;
  const dismiss = async (id: number) => {
    setRemoved((r) => new Set(r).add(id));
    try {
      await del(`api/events/${id}`);
    } catch (e) {
      setRemoved((r) => {
        const next = new Set(r);
        next.delete(id);
        return next;
      });
      toast.error(errorMessage(e));
    } finally {
      actions.refresh();
    }
  };
  if (!events.length) return <EmptyState icon={History} title="No history yet" text="Collected videos, status changes and errors are listed here." />;
  return (
    <>
      <Section>
        {groupByDay(events).map(([day, list]) => (
          <div key={day} className="feed-day">
            <h3 className="day-head">
              {day}
              <span className="count num">{list.length}</span>
            </h3>
            <div className="card feed" style={{ padding: "0 14px" }}>
              {list.map((e) => {
                const m = eventMeta(e.kind, e.level);
                return (
                  <div className="event has-dismiss" key={e.id}>
                    <button
                      type="button"
                      className="event-main"
                      disabled={!e.media_id && !e.job_id}
                      onClick={() => {
                        if (e.media_id) nav.push({ name: "media", id: e.media_id });
                        else if (e.job_id) openJob(e.job_id);
                      }}
                    >
                      <span className={`event-ico ${m.tone}`}>
                        <m.icon size={16} aria-hidden />
                      </span>
                      <span className="grow" style={{ minWidth: 0 }}>
                        <span className="event-msg">{e.message}</span>
                        <span className="event-meta">
                          <span className={`event-tag ${m.tone}`}>{m.tag}</span>
                          <span className="time" title={dateTime(e.created_at)}>
                            {timeOnly(e.created_at)} · {relative(e.created_at)}
                          </span>
                        </span>
                      </span>
                    </button>
                    <IconButton icon={X} size="sm" label="Dismiss entry" className="row-dismiss" onClick={() => void dismiss(e.id)} />
                  </div>
                );
              })}
            </div>
          </div>
        ))}
        {hasMore && (
          <div className="row" style={{ justifyContent: "center", padding: 16 }}>
            <Button
              variant="secondary"
              size="sm"
              loading={loading}
              onClick={async () => {
                const next = page + 1;
                setLoading(true);
                const res = await get<ActivityData>(`api/activity?events_page=${next}`).catch(() => null);
                setLoading(false);
                if (res) {
                  setOlder((o) => [...o, ...res.events]);
                  setMoreAvailable(res.events_more);
                  setPage(next);
                }
              }}
            >
              Show older
            </Button>
          </div>
        )}
      </Section>
      <ClearHistoryButton
        actions={actions}
        onDone={() => {
          setOlder([]);
          setMoreAvailable(null);
          setPage(0);
        }}
      />
    </>
  );
}

/** Events (newest first) grouped under "Today" / dated headings, order preserved. */
function groupByDay(events: EventItem[]): [string, EventItem[]][] {
  const out: [string, EventItem[]][] = [];
  let last = "";
  for (const e of events) {
    const k = dayKey(e.created_at);
    if (k !== last || !out.length) {
      out.push([dayLabel(e.created_at), [e]]);
      last = k;
    } else out[out.length - 1][1].push(e);
  }
  return out;
}
