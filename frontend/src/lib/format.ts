// Formatting helpers. Dates from the API are ISO strings in UTC; the owner's timezone
// (from settings) is used for display so the app and the bot show the same times.

// Every absolute time is formatted with an explicit IANA zone (never a fixed offset), so
// Intl applies standard/daylight time for the date being shown. Times stay UTC in storage
// and on the wire; this module is the only place they are converted, exactly once.
let zone: string | undefined;
export function setTimezone(tz: string | undefined): void {
  try {
    if (tz) new Intl.DateTimeFormat("en", { timeZone: tz });
    zone = tz;
  } catch {
    zone = undefined;
  }
}

/** The zone used for display: the configured one, or the device's if none is set. */
export function displayTimezone(): string {
  return zone ?? deviceTimezone() ?? "UTC";
}

/** This device's IANA timezone (e.g. "America/New_York"), if the browser reports one. */
export function deviceTimezone(): string | undefined {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || undefined;
  } catch {
    return undefined;
  }
}

/** "New York" for "America/New_York"; the last path segment with spaces. */
export function zoneCity(tz: string): string {
  if (tz === "UTC" || tz === "Etc/UTC") return "UTC";
  return (tz.split("/").pop() ?? tz).replace(/_/g, " ");
}

/** Short offset label for a zone at a given instant, e.g. "GMT-5" (EST) or "GMT-4" (EDT). */
export function zoneOffset(tz: string, at: Date = new Date()): string {
  try {
    const part = new Intl.DateTimeFormat("en", { timeZone: tz, timeZoneName: "shortOffset" })
      .formatToParts(at)
      .find((p) => p.type === "timeZoneName");
    return part?.value ?? "";
  } catch {
    return "";
  }
}

export function parseDate(iso: string | null | undefined): Date | null {
  if (!iso) return null;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? null : d;
}

export function duration(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds)) return "";
  const s = Math.max(0, Math.round(seconds));
  const m = Math.floor(s / 60);
  const r = s % 60;
  if (m >= 60) return `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
  return `${m}:${String(r).padStart(2, "0")}`;
}

export function bytes(n: number | null | undefined): string {
  if (n == null || !Number.isFinite(n)) return "—";
  if (n < 1024) return `${n} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let v = n / 1024;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i++;
  }
  return `${v >= 100 ? v.toFixed(0) : v.toFixed(1)} ${units[i]}`;
}

export function relative(iso: string | null | undefined, now = Date.now()): string {
  const d = parseDate(iso);
  if (!d) return "";
  const diff = (d.getTime() - now) / 1000;
  const abs = Math.abs(diff);
  const fmt = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
  if (abs < 45) return diff < 0 ? "just now" : "in a moment";
  if (abs < 3600) return fmt.format(Math.round(diff / 60), "minute");
  if (abs < 86400) return fmt.format(Math.round(diff / 3600), "hour");
  if (abs < 86400 * 7) return fmt.format(Math.round(diff / 86400), "day");
  return dateShort(iso);
}

export function dateShort(iso: string | null | undefined): string {
  const d = parseDate(iso);
  if (!d) return "";
  return new Intl.DateTimeFormat("en", { day: "numeric", month: "short", timeZone: zone }).format(d);
}

export function dateTime(iso: string | null | undefined): string {
  const d = parseDate(iso);
  if (!d) return "";
  return new Intl.DateTimeFormat("en", {
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    timeZone: zone,
  }).format(d);
}

export function dateTimeShort(iso: string | null | undefined): string {
  const d = parseDate(iso);
  if (!d) return "";
  return new Intl.DateTimeFormat("en", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: zone }).format(d);
}

export function timeOnly(iso: string | null | undefined): string {
  const d = parseDate(iso);
  if (!d) return "";
  return new Intl.DateTimeFormat("en", { hour: "2-digit", minute: "2-digit", timeZone: zone }).format(d);
}

/** Calendar day key in the owner's timezone, e.g. "2026-12-02". */
export function dayKey(iso: string | null | undefined): string {
  const d = parseDate(iso);
  if (!d) return "";
  return new Intl.DateTimeFormat("en-CA", { year: "numeric", month: "2-digit", day: "2-digit", timeZone: zone }).format(d);
}

export function dayLabel(iso: string | null | undefined): string {
  const d = parseDate(iso);
  if (!d) return "";
  const key = dayKey(iso);
  const today = dayKey(new Date().toISOString());
  const tomorrow = dayKey(new Date(Date.now() + 86400000).toISOString());
  if (key === today) return "Today";
  if (key === tomorrow) return "Tomorrow";
  return new Intl.DateTimeFormat("en", { weekday: "long", day: "numeric", month: "long", timeZone: zone }).format(d);
}

/**
 * "YYYY-MM-DDTHH:mm" for <input type="datetime-local">, as wall-clock time in the
 * configured zone. The server reads the typed value in that same zone, so the prefilled
 * time and the stored reminder agree even when the device is set to another zone.
 */
export function toLocalInput(d: Date): string {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-CA", {
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
      timeZone: zone,
    })
      .formatToParts(d)
      .map((p) => [p.type, p.value]),
  );
  return `${parts.year}-${parts.month}-${parts.day}T${parts.hour}:${parts.minute}`;
}

const CODEC_NAMES: Record<string, string> = { hevc: "HEVC", h265: "HEVC", vp9: "VP9", av1: "AV1", vp8: "VP8", h264: "H.264" };

/**
 * Honest description of the preview being played (V2.3). A preview exists either because
 * the original is too large for Telegram (then it is smaller) or because its format doesn't
 * play everywhere (then it is a converted H.264 copy, which may well be larger).
 */
export function previewNote(previewSize: number | null | undefined, originalSize: number | null | undefined, codec: string | null | undefined): string {
  const original = `The original (${bytes(originalSize)}) is kept for posting.`;
  if (previewSize != null && originalSize != null && previewSize < originalSize) return `Playing a smaller preview (${bytes(previewSize)}). ${original}`;
  const fmt = codec ? CODEC_NAMES[codec.toLowerCase()] ?? codec.toUpperCase() : null;
  const size = previewSize != null ? ` (${bytes(previewSize)})` : "";
  return `Playing an H.264 copy${size} made for compatibility${fmt ? `: ${fmt} doesn't play on every device` : ""}. ${original}`;
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`;
}

export function hostOf(url: string | null | undefined): string {
  if (!url) return "";
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "";
  }
}

/** Pill class for an Instagram connection state (see app/services/publishing.py). */
export function connectionTone(state: string): string {
  if (state === "connected" || state === "verified") return "ok";
  if (state === "auth_expired") return "failed";
  if (state === "unavailable") return "warn";
  return "info";
}

// ---- V2.5: countdowns and the weekly publishing timeline -------------------------------

/** Compact countdown to an instant: "now", "12m", "2h 14m", "3d 4h"; "" for the past. */
export function countdown(iso: string | null | undefined, now = Date.now()): string {
  const d = parseDate(iso);
  if (!d) return "";
  const s = Math.round((d.getTime() - now) / 1000);
  if (s < -60) return "";
  if (s < 60) return "now";
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m`;
  const h = Math.floor(m / 60);
  if (h < 48) return m % 60 ? `${h}h ${m % 60}m` : `${h}h`;
  const days = Math.floor(h / 24);
  return h % 24 ? `${days}d ${h % 24}h` : `${days}d`;
}

/** Add whole days to a "YYYY-MM-DD" calendar key (pure date arithmetic, zone-independent). */
export function addDays(key: string, n: number): string {
  const [y, m, d] = key.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10);
}

/**
 * The seven calendar keys of the week containing `todayKey` (Monday first), shifted by
 * `offset` weeks. `todayKey` comes from dayKey(), i.e. "today" in the owner's timezone.
 */
export function weekKeys(todayKey: string, offset = 0): string[] {
  const [y, m, d] = todayKey.split("-").map(Number);
  const dow = (new Date(Date.UTC(y, m - 1, d)).getUTCDay() + 6) % 7; // Monday = 0
  const monday = addDays(todayKey, -dow + offset * 7);
  return Array.from({ length: 7 }, (_, i) => addDays(monday, i));
}

/** Labels for a calendar key: { weekday: "Mon", day: "8", month: "Dec" }. */
export function keyParts(key: string): { weekday: string; day: string; month: string } {
  const [y, m, d] = key.split("-").map(Number);
  const date = new Date(Date.UTC(y, m - 1, d, 12));
  const f = (o: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat("en", { ...o, timeZone: "UTC" }).format(date);
  return { weekday: f({ weekday: "short" }), day: String(d), month: f({ month: "short" }) };
}

/** "Dec 8 – 14" / "Dec 29 – Jan 4" for a week of keys. */
export function weekRangeLabel(keys: string[]): string {
  const a = keyParts(keys[0]);
  const b = keyParts(keys[keys.length - 1]);
  return a.month === b.month ? `${a.month} ${a.day} – ${b.day}` : `${a.month} ${a.day} – ${b.month} ${b.day}`;
}

/** Today's calendar key in the owner's timezone. */
export function todayKey(now = Date.now()): string {
  return dayKey(new Date(now).toISOString());
}
