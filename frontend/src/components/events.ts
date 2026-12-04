import {
  AlertTriangle,
  Ban,
  Bell,
  Bot,
  CalendarClock,
  CalendarX2,
  CircleAlert,
  CircleCheck,
  CircleHelp,
  Download,
  Eraser,
  Info,
  ListMinus,
  ListPlus,
  Pause,
  Play,
  RotateCcw,
  RotateCw,
  Send,
  SkipForward,
  ThumbsUp,
  Trash2,
  Undo2,
  type LucideIcon,
} from "lucide-react";

export type EventTone = "success" | "error" | "warn" | "info" | "accent" | "neutral";

/** Icon, tone and a short visible tag for an Activity history entry (by backend `kind`). */
const META: Record<string, { icon: LucideIcon; tone: EventTone; tag: string }> = {
  collected: { icon: Download, tone: "success", tag: "Downloaded" },
  job_failed: { icon: CircleAlert, tone: "error", tag: "Download failed" },
  retry: { icon: RotateCw, tone: "neutral", tag: "Retry" },
  approved: { icon: ThumbsUp, tone: "success", tag: "Approved" },
  rejected: { icon: Ban, tone: "neutral", tag: "Rejected" },
  restored: { icon: RotateCcw, tone: "neutral", tag: "Restored" },
  discarded: { icon: Trash2, tone: "neutral", tag: "Discarded" },
  queued: { icon: ListPlus, tone: "accent", tag: "Queued" },
  unqueued: { icon: ListMinus, tone: "neutral", tag: "Unqueued" },
  skipped: { icon: SkipForward, tone: "neutral", tag: "Moved" },
  to_review: { icon: Undo2, tone: "neutral", tag: "Back to review" },
  scheduled: { icon: CalendarClock, tone: "neutral", tag: "Reminder set" },
  reminder: { icon: Bell, tone: "info", tag: "Reminder" },
  published: { icon: Send, tone: "info", tag: "Marked published" },
  unpublished: { icon: Undo2, tone: "neutral", tag: "Unmarked" },
  cleanup: { icon: Eraser, tone: "neutral", tag: "Cleanup" },
  publish_started: { icon: Send, tone: "info", tag: "Publishing" },
  ig_published: { icon: CircleCheck, tone: "success", tag: "Published" },
  ig_failed: { icon: CircleAlert, tone: "error", tag: "Publishing failed" },
  ig_uncertain: { icon: CircleHelp, tone: "warn", tag: "Check Instagram" },
  automation: { icon: Bot, tone: "accent", tag: "Automation" },
  auto_scheduled: { icon: Bot, tone: "accent", tag: "Auto scheduled" },
  auto_published: { icon: CircleCheck, tone: "success", tag: "Auto published" },
  auto_held: { icon: Pause, tone: "warn", tag: "Held" },
  auto_missed: { icon: AlertTriangle, tone: "warn", tag: "Missed" },
  auto_error: { icon: CircleAlert, tone: "error", tag: "Auto failed" },
  auto_canceled: { icon: CalendarX2, tone: "neutral", tag: "Canceled" },
  auto_rescheduled: { icon: CalendarClock, tone: "accent", tag: "Rescheduled" },
  auto_paused: { icon: Pause, tone: "warn", tag: "Paused" },
  auto_resumed: { icon: Play, tone: "success", tag: "Resumed" },
  auto_retry: { icon: RotateCw, tone: "neutral", tag: "Retry" },
};

export function eventMeta(kind: string, level: string): { icon: LucideIcon; tone: EventTone; tag: string } {
  const m = META[kind];
  if (m) return level === "error" && m.tone !== "error" ? { ...m, tone: "error" } : m;
  return level === "error" ? { icon: CircleAlert, tone: "error", tag: "Error" } : level === "warning" ? { icon: AlertTriangle, tone: "warn", tag: "Warning" } : { icon: Info, tone: "neutral", tag: "Info" };
}
