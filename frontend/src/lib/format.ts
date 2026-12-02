// Formatting helpers. Dates from the API are ISO strings in UTC; the owner's timezone
// (from settings) is used for display so the app and the bot show the same times.

let zone: string | undefined;
export function setTimezone(tz: string | undefined): void {
  try {
    if (tz) new Intl.DateTimeFormat("en", { timeZone: tz });
    zone = tz;
  } catch {
    zone = undefined;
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

/** "YYYY-MM-DDTHH:mm" for <input type="datetime-local"> in the browser's local time. */
export function toLocalInput(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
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
