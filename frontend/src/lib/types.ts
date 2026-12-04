// Shapes returned by the RepostKit API (see app/web/serialize.py and app/web/api.py).

export type Status =
  | "PENDING_REVIEW"
  | "APPROVED"
  | "QUEUED"
  | "MARKED_PUBLISHED"
  | "REJECTED"
  | "DISCARDED";

export type Action =
  | "approve"
  | "queue"
  | "unqueue"
  | "skip"
  | "reject"
  | "restore"
  | "mark_published"
  | "unmark_published"
  | "discard"
  | "save"
  | "unsave"
  | "to_review";

export interface MediaSummary {
  id: number;
  platform: string;
  platform_name: string;
  creator: string | null;
  /** "@name", or "u/name" on Reddit. */
  creator_handle: string | null;
  /** Where it was posted, e.g. "r/videos" (Reddit). */
  community: string | null;
  caption: string;
  status: Status;
  status_label: string;
  saved: boolean;
  duration: number | null;
  width: number | null;
  height: number | null;
  file_size: number | null;
  created_at: string;
  queue_position: number | null;
  scheduled_at: string | null;
  published_at: string | null;
  files_available: boolean;
  thumb_url: string | null;
  poster_url: string | null;
}

export interface Publication {
  id: number;
  status: string;
  account_name: string | null;
  permalink: string | null;
  published_at: string | null;
  error_code: string | null;
  error_message: string | null;
  source_variant: string | null;
  created_at: string;
  updated_at: string;
  is_open: boolean;
  /** "manual" (a tap) or "auto" (the V2.4 scheduler). */
  origin?: string;
}

/** Queue-card status shared with the classic dashboard (V2.4). */
export type AutoDisplay = "manual" | "reminder" | "scheduled" | "paused" | "publishing" | "published" | "failed" | "attention";

/** An automatic publication schedule (V2.4). */
export interface AutoSchedule {
  id: number;
  status: string;
  display: AutoDisplay;
  display_label: string;
  origin: "instant" | "delayed" | "individual";
  scheduled_at: string;
  requested_at: string | null;
  account_name: string | null;
  caption_source: string | null;
  attempts: number;
  hold_reason: string | null;
  attention: string | null;
  is_open: boolean;
  can_cancel: boolean;
  can_reschedule: boolean;
  can_pause: boolean;
  can_resume: boolean;
  irreversible: boolean;
  publication_id: number | null;
}

export interface AutomationStatus {
  mode: "manual" | "instant" | "delayed";
  mode_label: string;
  state: "manual" | "active" | "paused" | "instagram_unavailable";
  paused: boolean;
  enabled_at: string | null;
  account_name: string | null;
  instagram_configured: boolean;
  connection_state: string;
  scheduled: number;
  paused_items: number;
  attention: number;
  publishing: number;
  overdue: number;
  next: { schedule_id: number; media_id: number; at: string } | null;
  last_auto: { status: string; media_id: number; at: string; permalink: string | null } | null;
  scheduler: { last_tick_at: string | null; error: string | null; interval_seconds: number; grace_minutes: number };
}

export interface ActivationSummary {
  mode: string;
  mode_label: string;
  account_name: string | null;
  account_configured: boolean;
  connection_state: string;
  delay_minutes: number;
  delay_label: string;
  interval_label: string;
  caption_label: string;
  missed_policy_label: string;
}

export interface AutomationData {
  status: AutomationStatus;
  values: {
    automation_delay_minutes: number;
    automation_interval_minutes: number;
    automation_caption: string;
    automation_preset_id: number | null;
    automation_missed_policy: string;
    automation_upcoming_minutes: number;
    notify_auto_scheduled: string;
    notify_auto_upcoming: string;
    notify_auto_missed: string;
    notify_publish_success: string;
    notify_publish_failed: string;
  };
  options: {
    modes: Option<string>[];
    delays: Option<number>[];
    intervals: Option<number>[];
    captions: Option<string>[];
    presets: Option<number>[];
    missed: Option<string>[];
    upcoming: Option<number>[];
  };
  summaries: Record<"instant" | "delayed", ActivationSummary>;
  pending_auto: number;
  result?: { mode?: string; canceled?: number; overdue?: number; policy?: string };
}

export interface MediaDetail extends MediaSummary {
  original_caption: string | null;
  source_url: string | null;
  preview_size: number | null;
  preview_note: string | null;
  video_codec: string | null;
  audio_codec: string | null;
  container: string | null;
  updated_at: string;
  reminded_at: string | null;
  media_count: number | null;
  source_id_is_x_post: boolean;
  playback: { variant: "original" | "preview"; url: string; size: number | null } | null;
  original_available: boolean;
  download_url: string | null;
  actions: Action[];
  can_publish: boolean;
  publishing_open: boolean;
  publication: Publication | null;
  auto: AutoSchedule | null;
  can_auto_schedule: boolean;
}

export interface Job {
  id: number;
  platform: string | null;
  platform_name: string;
  url: string | null;
  status: string;
  stage: string;
  active: boolean;
  progress: number | null;
  attempts: number;
  error_code: string | null;
  error_message: string | null;
  has_detail: boolean;
  media_id: number | null;
  duplicate_of: number | null;
  created_at: string;
  updated_at: string;
  finished_at: string | null;
  error_detail?: string | null;
}

export interface EventItem {
  id: number;
  created_at: string;
  level: string;
  kind: string;
  message: string;
  media_id: number | null;
  job_id: number | null;
}

export interface UiSettings {
  interface_mode: "classic" | "miniapp";
  /** Colour mode (V2: "theme"). */
  theme: "system" | "dark" | "light";
  /** Visual identity (V2.5). */
  theme_family: "obsidian" | "glacier" | "studio";
  reduced_motion: boolean;
  library_view: "grid" | "list";
  timezone: string;
  /** What the Mini App's "Save Video" button does (V2.2). */
  video_save_method: "telegram" | "file";
}

export interface Bootstrap {
  app: { name: string; tagline: string; version: string };
  user: { id: number; first_name: string };
  settings: UiSettings;
  platforms: { key: string; name: string; available: boolean; note: string | null }[];
  bot_username: string | null;
  instagram: { configured: boolean };
  features: { telegram_delivery: boolean; ffmpeg: boolean };
}

export interface Dashboard {
  system: { status: "ok" | "degraded"; notes: string[] };
  counts: {
    pending: number;
    approved: number;
    queued: number;
    published: number;
    rejected: number;
    library: number;
    saved: number;
    failed_jobs: number;
    active_jobs: number;
  };
  storage: { media_bytes: number; free_bytes: number | null };
  active_jobs: Job[];
  recent: MediaSummary[];
  next_up: MediaSummary | null;
  instagram: { configured: boolean };
  automation?: {
    mode: string;
    mode_label: string;
    paused: boolean;
    attention: number;
    next: { schedule_id: number; at: string; item: MediaSummary } | null;
  };
}

export interface MediaPage {
  items: MediaSummary[];
  total: number;
  offset: number;
  limit: number;
  next_offset: number | null;
}

export interface QueueItem extends MediaSummary {
  auto?: AutoSchedule | null;
  publication?: Publication | null;
}

export interface QueueData {
  items: QueueItem[];
  timezone: string;
  total: number;
  automation?: { mode: string; paused: boolean; instagram_configured: boolean };
}

export interface Activity {
  active: Job[];
  recent: Job[];
  failed_count: number;
  events: EventItem[];
  events_page: number;
  events_more: boolean;
}

export interface Option<V = string | number> {
  value: V;
  label: string;
}

export interface SettingsData {
  values: Record<string, string | number | boolean>;
  options: {
    download_quality: Option<string>[];
    preview_quality: Option<string>[];
    caption_mode: Option<string>[];
    retention_days: Option<number>[];
    max_concurrent_downloads: Option<number>[];
    temp_message_minutes: Option<number>[];
    card_cleanup_hours: Option<number>[];
    interface_mode: Option<string>[];
    theme: Option<string>[];
    theme_family: Option<string>[];
    library_view: Option<string>[];
    video_save_method: Option<string>[];
    timezone: string[];
    notifications: { key: string; label: string; modes: Option<string>[] }[];
  };
}

export interface Preset {
  id: number;
  name: string;
  template: string;
  is_default: boolean;
}

export interface HashtagGroup {
  id: number;
  name: string;
  tags: string;
  is_default: boolean;
}

export interface CaptionsData {
  presets: Preset[];
  groups: HashtagGroup[];
  caption_mode: string;
  caption_modes: { key: string; label: string }[];
  variables: string[];
}

export interface StorageData {
  usage: {
    originals: number;
    previews: number;
    thumbnails: number;
    temp: number;
    logs: number;
    database: number;
    media_total: number;
    total: number;
    free: number | null;
  };
  retention: {
    days: number;
    auto_cleanup: boolean;
    eligible_count: number;
    eligible_bytes: number;
    eligible_statuses: string[];
  };
  chat: Record<string, number>;
}

export interface Connection {
  state: string;
  label: string;
  detail: string | null;
  account_name: string | null;
  checked_at?: string | null;
  warnings: string[];
}

export interface AccountsData {
  telegram: { bot_username: string | null; connected: boolean };
  instagram: { configured: boolean } & Connection;
}

export type Category =
  | "operational"
  | "degraded"
  | "failed"
  | "not_configured"
  | "not_verified"
  | "info";

export interface DiagnosticsData {
  overall: Category;
  generated_at: string;
  uptime: string;
  checks: { name: string; status: string; category: Category; detail: string }[];
  platforms: {
    key: string;
    name: string;
    category: Category;
    detail: string;
    last_success: string | null;
  }[];
  versions: Record<string, string>;
  recent_failures: Job[];
}

export interface PublishInfo {
  configured: boolean;
  connection: Connection;
  plan: { ok: boolean; variant: string | null; problems: string[]; warnings: string[] } | null;
  caption: string;
  publication: Publication | null;
}

export interface InspectedLink {
  platform: string;
  platform_name: string;
  url: string;
  needs_resolution: boolean;
  /** Recognised, but this platform can't be collected right now (and why). */
  unavailable: string | null;
  duplicate: MediaSummary | null;
  in_flight_job: number | null;
}

/** State of a native Telegram delivery started from the Mini App ("Save Video"). */
export interface Delivery {
  media_id: number;
  status: "idle" | "sending" | "sent" | "failed";
  message?: string;
  outcome?: "original" | "preview" | "too_large" | "missing" | "deleted" | "error" | null;
  as_video?: boolean | null;
  repeat?: boolean;
}
