import { Activity as ActivityIcon, CircleAlert, Download, History, Info, Plus } from "lucide-react";
import { useState } from "react";
import { useAddVideo } from "../components/AddVideo";
import { JobRow, useJobSheet } from "../components/jobs";
import { Button, EmptyState, ErrorState, ListSkeleton, Screen, Section, Segmented } from "../components/ui";
import { get } from "../lib/api";
import { dateTime, relative } from "../lib/format";
import { useNav } from "../lib/nav";
import { useActivity } from "../lib/queries";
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

function Downloads({ d }: { d: ActivityData }) {
  const openJob = useJobSheet();
  const add = useAddVideo();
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
        <Section title="Needs attention">
          <div className="card" style={{ padding: "0 14px" }}>
            {failed.map((j) => (
              <JobRow key={j.id} job={j} onOpen={() => openJob(j.id)} />
            ))}
          </div>
        </Section>
      )}
      {others.length > 0 && (
        <Section title="Recent">
          <div className="card" style={{ padding: "0 14px" }}>
            {others.map((j) => (
              <JobRow key={j.id} job={j} onOpen={() => openJob(j.id)} />
            ))}
          </div>
        </Section>
      )}
    </>
  );
}

function Events({ first }: { first: ActivityData }) {
  const [page, setPage] = useState(0);
  const nav = useNav();
  const openJob = useJobSheet();
  const [older, setOlder] = useState<EventItem[]>([]);
  const [moreAvailable, setMoreAvailable] = useState<boolean | null>(null);
  const [loading, setLoading] = useState(false);
  const seen = new Set(first.events.map((e) => e.id));
  const events = [...first.events, ...older.filter((e) => !seen.has(e.id))];
  const hasMore = moreAvailable ?? first.events_more;
  if (!events.length) return <EmptyState icon={History} title="No history yet" text="Collected videos, status changes and errors are listed here." />;
  return (
    <Section>
      <div className="card" style={{ padding: "0 14px" }}>
        {events.map((e) => (
          <button
            type="button"
            key={e.id}
            className="event"
            style={{ width: "100%", textAlign: "left" }}
            disabled={!e.media_id && !e.job_id}
            onClick={() => {
              if (e.media_id) nav.push({ name: "media", id: e.media_id });
              else if (e.job_id) openJob(e.job_id);
            }}
          >
            <span className={`event-ico${e.level === "error" ? " error" : ""}`}>{e.level === "error" ? <CircleAlert size={16} /> : <Info size={16} />}</span>
            <span className="grow">
              <span style={{ display: "block", fontSize: 14 }}>{e.message}</span>
              <span className="faint tiny" title={dateTime(e.created_at)}>
                {relative(e.created_at)}
              </span>
            </span>
          </button>
        ))}
      </div>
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
  );
}
