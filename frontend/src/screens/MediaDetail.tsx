import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Ban,
  Bot,
  CalendarClock,
  Check,
  ClipboardCopy,
  Download,
  ExternalLink,
  FileText,
  ListMinus,
  ListPlus,
  MoreHorizontal,
  Pencil,
  Plus,
  RotateCcw,
  Send,
  SkipForward,
  Star,
  ThumbsUp,
  Trash2,
  Undo2,
  VideoOff,
} from "lucide-react";
import { useState } from "react";
import { AutoCard, useAutoActions, useAutoSchedule, useScheduleChooser } from "../components/autopublish";
import { useCaptionEditor } from "../components/caption";
import { VideoPlayer } from "../components/media";
import { PublicationCard, usePublishSheet } from "../components/publish";
import { downloadVideoFile, SaveVideo } from "../components/save";
import { useConfirm, useMenu, type MenuItemSpec } from "../components/sheet";
import { Button, ErrorState, IconButton, LazyImg, PlatformGlyph, Screen, Section, Sk, StatusPill } from "../components/ui";
import { errorMessage, post } from "../lib/api";
import { bytes, dateTime, dateTimeShort, duration, hostOf, previewNote, relative } from "../lib/format";
import { useNav } from "../lib/nav";
import { keys, useDetail, useMediaAction } from "../lib/queries";
import { haptic, openExternal } from "../lib/telegram";
import { useToast } from "../lib/toast";
import type { Action, Bootstrap, MediaDetail as Detail } from "../lib/types";

const ACTION_TEXT: Record<Action, { label: string; done: string; icon: typeof Check }> = {
  approve: { label: "Approve", done: "Approved", icon: ThumbsUp },
  queue: { label: "Add to queue", done: "Added to the queue", icon: ListPlus },
  unqueue: { label: "Remove from queue", done: "Removed from the queue", icon: ListMinus },
  skip: { label: "Move to end", done: "Moved to the end of the queue", icon: SkipForward },
  reject: { label: "Reject", done: "Rejected", icon: Ban },
  restore: { label: "Restore", done: "Restored for review", icon: RotateCcw },
  mark_published: { label: "Mark as published", done: "Marked as published", icon: Check },
  unmark_published: { label: "Unmark published", done: "No longer marked as published", icon: Undo2 },
  discard: { label: "Discard", done: "Discarded — files deleted", icon: Trash2 },
  save: { label: "Save", done: "Saved", icon: Star },
  unsave: { label: "Unsave", done: "Removed from saved", icon: Star },
  to_review: { label: "Return to manual review", done: "Back in manual review", icon: Undo2 },
};

export function MediaDetail({ id, boot, enter }: { id: number; boot: Bootstrap; enter?: string }) {
  const q = useDetail(id);
  const d = q.data;
  const nav = useNav();
  const menu = useMenu();
  const editCaption = useCaptionEditor();

  const overflow = d ? <IconButton icon={MoreHorizontal} label="More actions" onClick={() => menu(undefined, moreItems)} /> : null;
  const actionMutation = useMediaAction();
  const toast = useToast();
  const confirm = useConfirm();
  const qc = useQueryClient();
  const chooser = useScheduleChooser();
  const autoSchedule = useAutoSchedule();
  const autoActions = useAutoActions(boot.settings.timezone);
  const publish = usePublishSheet();
  const [pending, setPending] = useState<Action | null>(null);

  const run = async (action: Action) => {
    if (!d) return;
    if (action === "discard") {
      const ok = await confirm({
        title: "Discard this video?",
        text: "Its files are deleted from this machine. The record stays, so the same link won't be collected again. This can't be undone.",
        confirm: "Discard",
        danger: true,
      });
      if (!ok) return;
    }
    if (action === "save" || action === "unsave") {
      // Safe & reversible: reflect immediately, roll back if the server refuses.
      const prev = qc.getQueryData<Detail>(keys.detail(id));
      if (prev) qc.setQueryData(keys.detail(id), { ...prev, saved: action === "save", actions: prev.actions.map((a) => (a === action ? (action === "save" ? "unsave" : "save") : a)) });
      haptic.select();
      actionMutation.mutate(
        { id, action },
        {
          onError: (e) => {
            if (prev) qc.setQueryData(keys.detail(id), prev);
            toast.error(errorMessage(e));
          },
        },
      );
      return;
    }
    setPending(action);
    actionMutation.mutate(
      { id, action },
      {
        onSuccess: () => {
          const undo = action === "reject" ? { label: "Undo", run: () => actionMutation.mutate({ id, action: "restore" }) } : undefined;
          toast.success(ACTION_TEXT[action].done, undo);
        },
        onError: (e) => toast.error(errorMessage(e)),
        onSettled: () => setPending(null),
      },
    );
  };

  // Captions only: videos go through <SaveVideo>, which tracks the background delivery.
  const send = useMutation({
    mutationFn: (what: "caption") => post<{ message: string }>(`api/media/${id}/send`, { what }),
    onSuccess: (r) => toast.success(r.message),
    onError: (e) => toast.error(errorMessage(e)),
  });

  const collectMore = useMutation({
    mutationFn: (n: number) => post<{ already_running: boolean }>(`api/media/${id}/collect-more`, { n }),
    onSuccess: (r, n) => {
      void qc.invalidateQueries({ queryKey: keys.activity });
      toast.success(r.already_running ? `Video ${n} is already downloading` : `Collecting video ${n} of this post`, { label: "View", run: () => nav.switchTab("activity") });
    },
    onError: (e) => toast.error(errorMessage(e)),
  });

  const saveMethod = boot.settings.video_save_method ?? "telegram";
  const sendVideo = useMutation({
    mutationFn: () => post<{ status: string; message: string }>(`api/media/${id}/send`, { what: "video", again: true }),
    onSuccess: (r) => (r.status === "failed" ? toast.error(r.message) : toast.success(r.status === "sending" ? "Sending to Telegram…" : r.message)),
    onError: (e) => toast.error(errorMessage(e)),
  });

  const copyCaption = async () => {
    if (!d?.caption) return;
    try {
      await navigator.clipboard.writeText(d.caption);
      toast.success("Caption copied");
    } catch {
      if (boot.features.telegram_delivery) send.mutate("caption");
      else toast.error("Copying isn't allowed here");
    }
  };

  const moreItems: MenuItemSpec[] = d
    ? [
        { label: "Download file", sub: "Save the original as a file on this device", icon: Download, onSelect: () => d.download_url && downloadVideoFile(d.download_url, d.id), hidden: !d.download_url || saveMethod === "file" || !boot.features.telegram_delivery },
        { label: "Send video to Telegram", sub: "Delivered by the bot to your chat", icon: Send, onSelect: () => sendVideo.mutate(), hidden: !boot.features.telegram_delivery || !d.files_available || saveMethod === "telegram" },
        { label: "Send caption to Telegram", icon: FileText, onSelect: () => send.mutate("caption"), hidden: !boot.features.telegram_delivery || !d.caption },
        { label: "Open original post", sub: hostOf(d.source_url), icon: ExternalLink, onSelect: () => openExternal(d.source_url!), hidden: !d.source_url },
        ...(d.source_id_is_x_post && (d.media_count ?? 0) > 1
          ? Array.from({ length: Math.min((d.media_count ?? 0) - 1, 4) }, (_, i) => ({ label: `Collect video ${i + 2} of this post`, icon: Plus, onSelect: () => collectMore.mutate(i + 2) }))
          : []),
        ...(["unmark_published", "skip", "unqueue", "to_review", "restore"] as Action[])
          .filter((a) => d.actions.includes(a))
          .map((a) => ({ label: ACTION_TEXT[a].label, icon: ACTION_TEXT[a].icon, onSelect: () => run(a) })),
        { label: "Discard video", sub: "Delete files, keep the record", icon: Trash2, danger: true, onSelect: () => run("discard"), hidden: !d.actions.includes("discard") },
      ]
    : [];

  return (
    <Screen
      title={d ? (d.creator_handle ?? d.platform_name) : "Video"}
      actions={
        <>
          {d && (d.actions.includes("save") || d.actions.includes("unsave")) && (
            <IconButton icon={Star} label={d.saved ? "Remove from saved" : "Save"} active={d.saved} onClick={() => run(d.saved ? "unsave" : "save")} />
          )}
          {overflow}
        </>
      }
      enter={enter}
      wide
    >
      {q.isError && !d ? (
        <ErrorState error={q.error} onRetry={() => q.refetch()} />
      ) : !d ? (
        <div className="section">
          <Sk h="auto" r={16} style={{ aspectRatio: "9 / 14", maxHeight: "60vh" }} />
          <Sk w="40%" h={18} style={{ marginTop: 16 }} />
          <Sk w="90%" style={{ marginTop: 10 }} />
        </div>
      ) : (
        <div className="detail-layout">
          <div className="media-col">
            {d.playback ? (
              <VideoPlayer key={d.playback.url.split("?")[0]} src={d.playback.url} poster={d.poster_url} variant={d.playback.variant} width={d.width} height={d.height} />
            ) : (
              <div className="player detail-media" style={{ aspectRatio: d.width && d.height ? `${d.width} / ${d.height}` : "9 / 16" }}>
                {d.files_available && d.poster_url && <LazyImg src={d.poster_url} className="player-poster" />}
                <div className="player-fallback" style={{ position: "relative", zIndex: 1, background: d.poster_url ? "rgba(0,0,0,.55)" : undefined, borderRadius: 12 }}>
                  <VideoOff size={26} />
                  <div className="strong">{d.files_available ? "No playable version" : "Files deleted"}</div>
                  <div className="small" style={{ opacity: 0.8 }}>
                    {d.files_available
                      ? d.preview_note || "This format can't play in the app. Download it or send it to Telegram instead."
                      : "This video was discarded or cleaned up by retention."}
                  </div>
                </div>
              </div>
            )}
            {d.files_available && (
              <SaveVideo id={d.id} downloadUrl={d.download_url} method={saveMethod} telegram={boot.features.telegram_delivery} />
            )}
            {d.playback?.variant === "preview" && (
              <p className="faint tiny" style={{ margin: "8px var(--gutter) 0" }}>
                {previewNote(d.preview_size, d.file_size, d.video_codec)}
              </p>
            )}
          </div>

          <div>
            <Section>
              <div className="row gap-8" style={{ flexWrap: "wrap", marginTop: 4 }}>
                <StatusPill status={d.status} full={d.status_label} />
                <span className="pill">
                  <PlatformGlyph platform={d.platform} size={12} /> {d.platform_name}
                </span>
                {d.community && <span className="pill">{d.community}</span>}
                {d.queue_position != null && <span className="pill queued">#{d.queue_position} in queue</span>}
                <span className="faint small">#{d.id}</span>
              </div>
              {d.auto?.is_open && <AutoCard auto={d.auto} onOpen={() => menu("Automatic publication", autoActions(d))} />}
              {d.status === "QUEUED" && !(d.auto?.is_open && !d.scheduled_at) && (
                <button type="button" className="card next-up" style={{ marginTop: 12 }} onClick={() => chooser(d, boot.settings.timezone, d.can_auto_schedule && !d.auto?.is_open)}>
                  <span className="stat-ico" style={{ background: "var(--accent-soft)", color: "var(--accent-text)", width: 38, height: 38, borderRadius: 11 }}>
                    <CalendarClock size={19} />
                  </span>
                  <span className="grow">
                    <span className="strong" style={{ display: "block" }}>
                      {d.scheduled_at ? dateTime(d.scheduled_at) : "Not scheduled"}
                    </span>
                    <span className="muted small">
                      {d.scheduled_at ? (d.reminded_at ? "Reminder sent" : `Reminder ${relative(d.scheduled_at)}`) : d.can_auto_schedule && !d.auto?.is_open ? "Tap to set a reminder or schedule automatic publication" : "Tap to set a posting reminder"}
                    </span>
                  </span>
                  <Pencil size={16} className="faint" />
                </button>
              )}
            </Section>

            <PrimaryActions d={d} pending={pending} run={run} onPublish={() => publish(d.id)} onAuto={() => autoSchedule(d.id, null, boot.settings.timezone)} />

            {d.publishing_open && (
              <div className="section">
                <p className="faint tiny" style={{ margin: "0 4px" }}>
                  Status changes are paused while this video is being published.
                </p>
              </div>
            )}

            {d.publication && (
              <Section title="Instagram">
                <PublicationCard pub={d.publication} mediaId={d.id} />
              </Section>
            )}

            <Section
              title="Caption"
              action={
                <div className="row gap-4">
                  {d.caption && <IconButton icon={ClipboardCopy} label="Copy caption" size="sm" onClick={copyCaption} />}
                  {d.status !== "DISCARDED" && <IconButton icon={Pencil} label="Edit caption" size="sm" onClick={() => editCaption(d)} />}
                </div>
              }
            >
              <button
                type="button"
                className="card card-pad pre"
                style={{ width: "100%", textAlign: "left", fontSize: 14.5, lineHeight: 1.5 }}
                onClick={() => d.status !== "DISCARDED" && editCaption(d)}
                aria-label="Edit caption"
              >
                {d.caption || <span className="faint">No caption yet — tap to write one.</span>}
              </button>
              <div className="row" style={{ justifyContent: "flex-end", margin: "6px 4px 0" }}>
                <span className={`counter${d.caption.length > 2200 ? " over" : ""}`}>{d.caption.length.toLocaleString()} characters</span>
              </div>
              {d.original_caption && d.original_caption !== d.caption && (
                <details style={{ marginTop: 4 }}>
                  <summary className="small muted" style={{ cursor: "pointer", padding: "6px 4px" }}>
                    Original caption from {d.platform_name}
                  </summary>
                  <div className="card card-pad pre small muted">{d.original_caption}</div>
                </details>
              )}
            </Section>

            <Section title="Details">
              <dl className="kv" style={{ margin: 0 }}>
                <KV k="Collected" v={dateTimeShort(d.created_at)} />
                <KV k="Duration" v={duration(d.duration) || "—"} />
                <KV k="Resolution" v={d.width && d.height ? `${d.width}×${d.height}` : "—"} />
                <KV k="Size" v={bytes(d.file_size)} />
                <KV k="Format" v={[d.container, d.video_codec, d.audio_codec ?? (d.video_codec ? "no audio" : null)].filter(Boolean).join(" · ") || "—"} />
                <KV k={d.published_at ? "Published" : "Updated"} v={dateTimeShort(d.published_at ?? d.updated_at)} />
              </dl>
              {d.source_url && (
                <Button variant="ghost" block icon={ExternalLink} style={{ marginTop: 10 }} onClick={() => openExternal(d.source_url!)}>
                  Open on {d.platform_name}
                </Button>
              )}
            </Section>
          </div>
        </div>
      )}
    </Screen>
  );
}

function KV({ k, v }: { k: string; v: string }) {
  return (
    <div>
      <dt>{k}</dt>
      <dd className="ellipsis">{v}</dd>
    </div>
  );
}

/** The 1–3 actions that matter most for the video's current status. */
function PrimaryActions({ d, pending, run, onPublish, onAuto }: { d: Detail; pending: Action | null; run: (a: Action) => void; onPublish: () => void; onAuto: () => void }) {
  const has = (a: Action) => d.actions.includes(a);
  const btn = (a: Action, variant: "primary" | "secondary" | "tonal" | "danger" = "secondary", label?: string) =>
    has(a) ? (
      <Button key={a} variant={variant} icon={ACTION_TEXT[a].icon} loading={pending === a} disabled={!!pending && pending !== a} onClick={() => run(a)}>
        {label ?? ACTION_TEXT[a].label}
      </Button>
    ) : null;
  let rows: (React.ReactNode | null)[] = [];
  switch (d.status) {
    case "PENDING_REVIEW":
      rows = [btn("approve", "primary"), btn("queue", "tonal", "Queue"), btn("reject", "secondary")];
      break;
    case "APPROVED":
      rows = [btn("queue", "primary"), btn("mark_published", "secondary", "Mark published")];
      break;
    case "QUEUED":
      rows = [btn("mark_published", "primary", "Mark published"), btn("unqueue", "secondary", "Unqueue")];
      break;
    case "MARKED_PUBLISHED":
      rows = [btn("unmark_published", "secondary")];
      break;
    case "REJECTED":
      rows = [btn("restore", "primary", "Restore for review"), btn("discard", "danger", "Discard")];
      break;
    default:
      rows = [];
  }
  rows = rows.filter(Boolean);
  if (!rows.length && !d.can_publish) return null;
  return (
    <div className="section">
      <div className="btn-row">{rows}</div>
      {d.can_publish && (
        <Button variant="tonal" block icon={Send} style={{ marginTop: 8 }} onClick={onPublish}>
          Publish to Instagram…
        </Button>
      )}
      {d.can_auto_schedule && !d.auto?.is_open && (
        <Button variant="secondary" block icon={Bot} style={{ marginTop: 8 }} onClick={onAuto}>
          Publish automatically later…
        </Button>
      )}
    </div>
  );
}
