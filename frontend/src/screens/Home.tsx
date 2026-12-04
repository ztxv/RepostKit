import { useQueryClient } from "@tanstack/react-query";
import { Bell, Bot, CircleAlert, Clock3, Link2, ListOrdered, Pause, Play, Plus, Send, ThumbsUp } from "lucide-react";
import { useAddVideo } from "../components/AddVideo";
import { JobRow, useJobSheet } from "../components/jobs";
import { MediaCard, Thumb } from "../components/media";
import { WeekTimeline } from "../components/timeline";
import { Button, ErrorState, Screen, Section, Sk, Stat } from "../components/ui";
import { errorMessage, post } from "../lib/api";
import { countdown, dateTime, plural, relative } from "../lib/format";
import { useNow } from "../lib/hooks";
import { useNav } from "../lib/nav";
import { keys, useAutomationMutation, useDashboard } from "../lib/queries";
import { useToast } from "../lib/toast";
import type { Bootstrap, Dashboard, MediaSummary } from "../lib/types";
import { setLibraryPreset } from "./Library";

export function Home({ boot, enter }: { boot: Bootstrap; enter?: string }) {
  const q = useDashboard();
  const nav = useNav();
  const add = useAddVideo();
  const openJob = useJobSheet();
  const d = q.data;
  const goLibrary = (status: string) => {
    setLibraryPreset(status);
    nav.switchTab("library");
  };
  const header = (
    <div className="home-head grow">
      <div className="brand home-brand">
        <img src="logo.svg" alt="" width={34} height={34} />
        <div style={{ minWidth: 0 }}>
          <div className="wordmark">
            Repost<b>Kit</b>
          </div>
          <div className="tagline ellipsis">{boot.app.tagline}</div>
        </div>
      </div>
      <div className="home-title">
        <h1 className="page-title">Overview</h1>
        <p className="page-sub">Collect, review and publish — your personal media workspace.</p>
      </div>
    </div>
  );
  const status = d && (
    <button
      type="button"
      className={`status-dot${d.system.status === "degraded" ? " degraded" : ""}`}
      onClick={() => nav.push({ name: "diagnostics" })}
      aria-label={d.system.status === "ok" ? "System operational — open diagnostics" : "System degraded — open diagnostics"}
    >
      <i aria-hidden />
      {d.system.status === "ok" ? "Running" : "Check"}
    </button>
  );
  const empty = d && d.counts.library === 0 && d.counts.active_jobs === 0 && d.counts.published === 0 && d.counts.rejected === 0;

  return (
    <Screen leading={header} actions={status} enter={enter} noBack wide>
      {q.isError && !d ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : (
        <div className="home">
          {d && (
            <div className="section home-status" aria-label="Status">
              <span className={`chip-static${d.instagram.configured ? "" : " off"}`}>
                <i aria-hidden className={d.instagram.configured ? "on" : ""} />
                {d.instagram.configured ? "Instagram connected" : "Instagram not set up"}
              </span>
              {d.automation && (
                <button type="button" className="chip-static" onClick={() => nav.push({ name: "automation" })}>
                  <Bot size={13} aria-hidden />
                  {d.automation.paused ? "Automation paused" : d.automation.mode_label}
                </button>
              )}
            </div>
          )}

          <div className="section home-collect">
            <button type="button" className="add-cta" onClick={() => add()} aria-label="Add a video link">
              <Link2 size={18} className="faint" aria-hidden />
              <span className="ph">Paste a TikTok, Instagram or X link…</span>
              <span className="go">
                <Plus size={17} aria-hidden /> <span>Collect</span>
              </span>
            </button>
          </div>

          {d?.system.notes.map((n) => (
            <div className="section" key={n}>
              <div className="banner warn">
                <CircleAlert size={18} />
                <span className="grow">{n}</span>
              </div>
            </div>
          ))}

          {d && d.counts.failed_jobs > 0 && (
            <div className="section">
              <button type="button" className="banner error" onClick={() => nav.switchTab("activity")}>
                <CircleAlert size={18} />
                <span className="grow">{plural(d.counts.failed_jobs, "download")} failed. Tap to review and retry.</span>
              </button>
            </div>
          )}

          {empty ? (
            <Section>
              <div className="card onboard">
                <h2>Welcome to RepostKit</h2>
                <p className="muted" style={{ marginTop: 6 }}>
                  Collect short videos, review them, and keep a posting queue — all on your own machine.
                </p>
                <ol className="steps">
                  <li>
                    <span className="n">1</span>
                    <span>Paste a TikTok, Instagram or X link above — or share it to the bot in Telegram.</span>
                  </li>
                  <li>
                    <span className="n">2</span>
                    <span>Review it in your Library: approve, add to the queue, or reject.</span>
                  </li>
                  <li>
                    <span className="n">3</span>
                    <span>Schedule queue items for a reminder — or, if you choose, for automatic publication.</span>
                  </li>
                </ol>
                <Button variant="primary" block icon={Plus} onClick={() => add()}>
                  Add your first video
                </Button>
              </div>
            </Section>
          ) : (
            <>
              <Section className="home-metrics">
                <div className="metrics stats">
                  <Stat label="To review" value={d?.counts.pending} icon={Clock3} onClick={() => goLibrary("pending")} />
                  <Stat label="Approved" value={d?.counts.approved} icon={ThumbsUp} onClick={() => goLibrary("approved")} />
                  <Stat label="In queue" value={d?.counts.queued} icon={ListOrdered} onClick={() => nav.switchTab("queue")} />
                  <Stat label="Published" value={d?.counts.published} icon={Send} onClick={() => goLibrary("published")} />
                </div>
              </Section>

              <div className="section home-cols">
                <div className="home-main">
                  {d ? <Upcoming d={d} /> : <Sk h={132} r={14} />}
                  <WeekTimeline />
                </div>
                <div className="home-side">
                  {d?.automation && <AutomationPanel a={d.automation} />}
                  {d && d.active_jobs.length > 0 && (
                    <section className="panel" aria-labelledby="dl-title">
                      <div className="panel-head">
                        <h2 className="section-title" id="dl-title">
                          Downloading
                        </h2>
                        <button type="button" className="link-btn" onClick={() => nav.switchTab("activity")}>
                          Activity
                        </button>
                      </div>
                      {d.active_jobs.map((j) => (
                        <JobRow key={j.id} job={j} onOpen={() => openJob(j.id)} />
                      ))}
                    </section>
                  )}
                </div>
              </div>

              <Section title="Recent" className="home-recent" action={<button className="link-btn" onClick={() => goLibrary("active")}>Library</button>}>
                {!d ? (
                  <div className="recent-media">
                    {Array.from({ length: 4 }, (_, i) => (
                      <Sk key={i} h="auto" r={12} style={{ aspectRatio: "9 / 14" }} />
                    ))}
                  </div>
                ) : d.recent.length === 0 ? (
                  <p className="muted small" style={{ padding: "4px 4px 0" }}>
                    Nothing in the library right now.
                  </p>
                ) : (
                  <div className="recent-media">
                    {d.recent.map((m) => (
                      <MediaCard key={m.id} item={m} onOpen={() => nav.push({ name: "media", id: m.id })} />
                    ))}
                  </div>
                )}
              </Section>
            </>
          )}
        </div>
      )}
    </Screen>
  );
}

type Next = { kind: "auto" | "reminder" | "queue"; at: string | null; item: MediaSummary };

/** The next thing that will happen in the queue: an automatic publication or a reminder. */
function Upcoming({ d }: { d: Dashboard }) {
  const nav = useNav();
  const now = useNow(30_000);
  const a = d.automation?.next;
  const up = d.next_up;
  const primary: Next | null = a
    ? { kind: "auto", at: a.at, item: a.item }
    : up
      ? { kind: up.scheduled_at ? "reminder" : "queue", at: up.scheduled_at, item: up }
      : null;
  const then: Next | null = a && up && up.id !== a.item.id ? { kind: up.scheduled_at ? "reminder" : "queue", at: up.scheduled_at, item: up } : null;
  const paused = !!d.automation?.paused;
  return (
    <section className="panel upcoming" aria-labelledby="up-title">
      <div className="panel-head">
        <h2 className="section-title" id="up-title">
          Up next
        </h2>
        <button type="button" className="link-btn" onClick={() => nav.switchTab("queue")}>
          Queue
        </button>
      </div>
      {!primary ? (
        <div className="up-empty">
          <p className="muted small">Nothing is queued. Approve videos in the Library, then schedule a reminder or an automatic publication.</p>
          <Button size="sm" variant="secondary" icon={ListOrdered} onClick={() => nav.switchTab("queue")}>
            Open queue
          </Button>
        </div>
      ) : (
        <>
          <button
            type="button"
            className="up-main"
            data-testid={primary.kind === "auto" ? "home-next-auto" : undefined}
            onClick={() => nav.push({ name: "media", id: primary.item.id })}
          >
            <Thumb item={primary.item} />
            <span className="up-body">
              <KindTag kind={primary.kind} paused={paused} position={primary.item.queue_position} />
              <span className="up-name ellipsis">{primary.item.creator_handle ?? primary.item.platform_name}</span>
              <span className="up-caption clamp-2">{primary.item.caption || "No caption"}</span>
              {primary.at && (
                <span className="up-when">
                  <span className="time">{dateTime(primary.at)}</span>
                  {!paused || primary.kind !== "auto" ? (
                    <span className="countdown num" aria-label={relative(primary.at, now)}>
                      {countdown(primary.at, now) === "now" ? "due now" : countdown(primary.at, now) ? `in ${countdown(primary.at, now)}` : relative(primary.at, now)}
                    </span>
                  ) : (
                    <span className="countdown num paused">on hold</span>
                  )}
                </span>
              )}
            </span>
          </button>
          {then && (
            <button type="button" className="up-then" onClick={() => nav.push({ name: "media", id: then.item.id })}>
              <span className="eyebrow">Then</span>
              <span className="ellipsis grow">
                {then.item.creator_handle ?? then.item.platform_name}
                <span className="faint"> · {then.at ? `reminder ${dateTime(then.at)}` : `#${then.item.queue_position} in queue, not scheduled`}</span>
              </span>
            </button>
          )}
        </>
      )}
    </section>
  );
}

function KindTag({ kind, paused, position }: { kind: Next["kind"]; paused: boolean; position: number | null }) {
  if (kind === "auto")
    return (
      <span className={`kind-tag auto${paused ? " held" : ""}`}>
        {paused ? <Pause size={12} aria-hidden /> : <Bot size={12} aria-hidden />}
        {paused ? "Automatic · paused" : "Automatic publication"}
      </span>
    );
  if (kind === "reminder")
    return (
      <span className="kind-tag reminder">
        <Bell size={12} aria-hidden /> Reminder only
      </span>
    );
  return (
    <span className="kind-tag">
      <ListOrdered size={12} aria-hidden /> #{position} in queue · not scheduled
    </span>
  );
}

/** Publishing mode and the master pause, using the same V2.4 endpoints as Settings. */
function AutomationPanel({ a }: { a: NonNullable<Dashboard["automation"]> }) {
  const nav = useNav();
  const toast = useToast();
  const qc = useQueryClient();
  const pause = useAutomationMutation(() => post("api/automation/pause"));
  const resume = useAutomationMutation(() => post("api/automation/resume"));
  const manual = a.mode === "manual";
  const busy = pause.isPending || resume.isPending;
  const toggle = () => {
    const m = a.paused ? resume : pause;
    m.mutate(undefined, {
      onSuccess: (r) => {
        void qc.invalidateQueries({ queryKey: keys.dashboard });
        const n = (r as { result?: { overdue?: number } }).result?.overdue ?? 0;
        toast.success(a.paused ? (n ? `Resumed · ${plural(n, "overdue publication")}` : "Automatic publishing resumed") : "Automatic publishing paused");
      },
      onError: (e) => toast.error(errorMessage(e)),
    });
  };
  const tone = manual ? "neutral" : a.paused ? "warn" : "ok";
  return (
    <section className="panel auto-panel" aria-labelledby="auto-title" data-testid="home-automation">
      <div className="panel-head">
        <h2 className="section-title" id="auto-title">
          Publishing
        </h2>
        <button type="button" className="link-btn" onClick={() => nav.push({ name: "automation" })}>
          Settings
        </button>
      </div>
      <div className="auto-state">
        <span className={`state-dot ${tone}`} aria-hidden />
        <span className="strong">{manual ? "Manual review" : a.paused ? `${a.mode_label} · paused` : a.mode_label}</span>
      </div>
      <p className="small muted" style={{ marginTop: 4 }}>
        {manual
          ? "Nothing publishes by itself. You publish each video when you choose."
          : a.paused
            ? "Scheduled videos keep their times but won't publish until you resume."
            : a.next
              ? `Next automatic publication ${relative(a.next.at)}.`
              : "Nothing is scheduled to publish automatically."}
      </p>
      {a.attention > 0 && (
        <button type="button" className="banner warn" style={{ marginTop: 12 }} onClick={() => nav.switchTab("queue")}>
          <CircleAlert size={16} aria-hidden />
          <span className="grow small">{plural(a.attention, "automatic publication")} need your attention.</span>
        </button>
      )}
      {!manual && (
        <Button
          size="sm"
          block
          variant={a.paused ? "primary" : "secondary"}
          icon={a.paused ? Play : Pause}
          loading={busy}
          onClick={toggle}
          style={{ marginTop: 12 }}
          data-testid="home-pause-toggle"
        >
          {a.paused ? "Resume automatic publishing" : "Pause automatic publishing"}
        </Button>
      )}
    </section>
  );
}
