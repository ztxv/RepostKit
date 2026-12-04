import { Bot, CalendarClock, CircleAlert, Clock3, Link2, ListOrdered, Plus, Send, ThumbsUp } from "lucide-react";
import { useAddVideo } from "../components/AddVideo";
import { JobRow, useJobSheet } from "../components/jobs";
import { MediaCard, Thumb } from "../components/media";
import { PausedBanner } from "./Queue";
import { Button, ErrorState, Screen, Section, Sk, StatusPill } from "../components/ui";
import { dateTime, plural, relative } from "../lib/format";
import { useNav } from "../lib/nav";
import { useDashboard } from "../lib/queries";
import type { Bootstrap } from "../lib/types";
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
  const brand = (
    <div className="brand grow">
      <img src="logo.svg" alt="" width={34} height={34} />
      <div style={{ minWidth: 0 }}>
        <div className="wordmark">
          Repost<b>Kit</b>
        </div>
        <div className="tagline ellipsis">{boot.app.tagline}</div>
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
    <Screen leading={brand} actions={status} enter={enter} noBack>
      {q.isError && !d ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : (
        <>
          <div className="section">
            <button type="button" className="add-cta" onClick={() => add()} aria-label="Add a video link">
              <Link2 size={20} className="faint" aria-hidden />
              <span className="ph">Paste a video link…</span>
              <span className="go">
                <Plus size={18} aria-hidden /> Add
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
                <span className="grow">
                  {plural(d.counts.failed_jobs, "download")} failed. Tap to review and retry.
                </span>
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
              <Section>
                <div className="stats">
                  <Stat label="To review" value={d?.counts.pending} icon={Clock3} tone="amber" onClick={() => goLibrary("pending")} />
                  <Stat label="Approved" value={d?.counts.approved} icon={ThumbsUp} tone="green" onClick={() => goLibrary("approved")} />
                  <Stat label="In queue" value={d?.counts.queued} icon={ListOrdered} tone="accent" onClick={() => nav.switchTab("queue")} />
                  <Stat label="Published" value={d?.counts.published} icon={Send} tone="blue" onClick={() => goLibrary("published")} />
                </div>
              </Section>

              {d && d.active_jobs.length > 0 && (
                <Section title="Downloading" action={<button className="link-btn" onClick={() => nav.switchTab("activity")}>Activity</button>}>
                  <div className="card" style={{ padding: "0 14px" }}>
                    {d.active_jobs.map((j) => (
                      <JobRow key={j.id} job={j} onOpen={() => openJob(j.id)} />
                    ))}
                  </div>
                </Section>
              )}

              {d?.automation?.paused && <PausedBanner />}
              {d?.automation && !d.automation.paused && d.automation.attention > 0 && (
                <Section>
                  <button type="button" className="banner warn row gap-8" style={{ width: "100%", textAlign: "left" }} onClick={() => nav.switchTab("queue")}>
                    <CircleAlert size={16} aria-hidden />
                    <span className="grow small">{plural(d.automation.attention, "automatic publication")} need your attention.</span>
                  </button>
                </Section>
              )}
              {d?.automation?.next && (
                <Section title="Next automatic publication" action={<button className="link-btn" onClick={() => nav.push({ name: "automation" })}>Automation</button>}>
                  <button type="button" className="card next-up" data-testid="home-next-auto" onClick={() => nav.push({ name: "media", id: d.automation!.next!.item.id })}>
                    <Thumb item={d.automation.next.item} />
                    <span className="grow">
                      <span className="strong ellipsis" style={{ display: "block" }}>
                        {d.automation.next.item.creator_handle ?? d.automation.next.item.platform_name}
                      </span>
                      <span className="muted small clamp-2" style={{ marginTop: 2 }}>
                        {d.automation.next.item.caption || "No caption"}
                      </span>
                      <span className="when">
                        <Bot size={14} aria-hidden />
                        {dateTime(d.automation.next.at)} · {d.automation.paused ? "paused" : relative(d.automation.next.at)}
                      </span>
                    </span>
                  </button>
                </Section>
              )}

              {d?.next_up && (
                <Section title="Up next" action={<button className="link-btn" onClick={() => nav.switchTab("queue")}>Queue</button>}>
                  <button type="button" className="card next-up" onClick={() => nav.push({ name: "media", id: d.next_up!.id })}>
                    <Thumb item={d.next_up} />
                    <span className="grow">
                      <span className="strong ellipsis" style={{ display: "block" }}>
                        {d.next_up.creator_handle ?? d.next_up.platform_name}
                      </span>
                      <span className="muted small clamp-2" style={{ marginTop: 2 }}>
                        {d.next_up.caption || "No caption"}
                      </span>
                      <span className={`when${d.next_up.scheduled_at ? "" : " none"}`}>
                        <CalendarClock size={14} aria-hidden />
                        {d.next_up.scheduled_at ? `${dateTime(d.next_up.scheduled_at)} · ${relative(d.next_up.scheduled_at)}` : `#${d.next_up.queue_position} in queue · not scheduled`}
                      </span>
                    </span>
                  </button>
                </Section>
              )}

              <Section title="Recent" action={<button className="link-btn" onClick={() => goLibrary("active")}>See all</button>}>
                {!d ? (
                  <div className="rail">
                    {Array.from({ length: 4 }, (_, i) => (
                      <Sk key={i} h="auto" r={14} style={{ aspectRatio: "9 / 14" }} />
                    ))}
                  </div>
                ) : d.recent.length === 0 ? (
                  <p className="muted small" style={{ padding: "4px 4px 0" }}>
                    Nothing in the library right now.
                  </p>
                ) : (
                  <div className="rail">
                    {d.recent.map((m) => (
                      <MediaCard key={m.id} item={m} onOpen={() => nav.push({ name: "media", id: m.id })} />
                    ))}
                  </div>
                )}
              </Section>

              {d && (
                <Section>
                  <div className="row gap-8 faint small" style={{ justifyContent: "center", flexWrap: "wrap", padding: "4px 0 8px" }}>
                    <StatusPill status="REJECTED" full={`${d.counts.rejected} rejected`} />
                    <span className="pill">★ {d.counts.saved} saved</span>
                    <span className="pill">{d.instagram.configured ? "Instagram connected" : "Instagram not set up"}</span>
                    {d.automation && (
                      <button type="button" className="pill" onClick={() => nav.push({ name: "automation" })}>
                        <Bot size={12} aria-hidden /> {d.automation.paused ? "Automation paused" : d.automation.mode_label}
                      </button>
                    )}
                  </div>
                </Section>
              )}
            </>
          )}
        </>
      )}
    </Screen>
  );
}

function Stat({ label, value, icon: Icon, tone, onClick }: { label: string; value: number | undefined; icon: React.ComponentType<{ size?: number }>; tone: "amber" | "green" | "accent" | "blue"; onClick: () => void }) {
  const colors = {
    amber: ["var(--warn-soft)", "var(--warn)"],
    green: ["var(--success-soft)", "var(--success)"],
    accent: ["var(--accent-soft)", "var(--accent-text)"],
    blue: ["var(--info-soft)", "var(--info)"],
  }[tone];
  return (
    <button type="button" className="stat" onClick={onClick} aria-label={`${label}: ${value ?? "loading"}`}>
      <span className="stat-top">
        {label}
        <span className="stat-ico" style={{ background: colors[0], color: colors[1] }}>
          <Icon size={16} />
        </span>
      </span>
      {value === undefined ? <Sk w={44} h={26} /> : <span className="stat-value">{value}</span>}
    </button>
  );
}
