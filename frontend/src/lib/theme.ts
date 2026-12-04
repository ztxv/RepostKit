// Appearance (V2.5): theme family × colour mode.
//
// The owner's choice is stored server-side (settings `theme_family` + `theme`) so it follows
// them across devices. A copy is cached in localStorage so public/theme-boot.js can paint
// the right appearance before React starts (no flash of the default theme). "System"
// stays device-specific by nature: it resolves against this device's Telegram / OS scheme.
//
// Applying an appearance only flips two attributes on <html>; every colour, radius and
// font comes from CSS custom properties (src/styles/tokens.css). Nothing here touches
// publishing, scheduling or any other server state.

export type Family = "obsidian" | "glacier" | "studio";
export type Mode = "system" | "light" | "dark";
export type Scheme = "light" | "dark";

export const FAMILIES: Family[] = ["obsidian", "glacier", "studio"];
export const MODES: Mode[] = ["light", "dark", "system"];
export const DEFAULT_FAMILY: Family = "obsidian";
export const DEFAULT_MODE: Mode = "system";

export const FAMILY_META: Record<Family, { name: string; tagline: string; text: string }> = {
  obsidian: {
    name: "Obsidian",
    tagline: "Industrial minimalism",
    text: "Precise and technical. Near-black surfaces, thin rules, crisp numbers.",
  },
  glacier: {
    name: "Glacier",
    tagline: "Soft futurism",
    text: "Cool, layered panels with gentle depth and soft corners.",
  },
  studio: {
    name: "Studio",
    tagline: "Editorial minimalism",
    text: "Warm paper tones, ink text and editorial serif headings.",
  },
};

export const CACHE_KEY = "rk.appearance";
export const NAV_KEY = "rk.nav";

export function isFamily(v: unknown): v is Family {
  return typeof v === "string" && (FAMILIES as string[]).includes(v);
}
export function isMode(v: unknown): v is Mode {
  return typeof v === "string" && (MODES as string[]).includes(v);
}

/** Explicit Light/Dark always win; System follows Telegram, then the device. */
export function resolveScheme(mode: Mode, telegram: Scheme | null, device: Scheme): Scheme {
  if (mode === "light" || mode === "dark") return mode;
  return telegram ?? device;
}

export interface Appearance {
  family: Family;
  mode: Mode;
}

/** Read the cached appearance (never throws; storage can be unavailable in WebViews). */
export function readCache(storage: Pick<Storage, "getItem"> | null = safeStorage()): Appearance {
  try {
    const raw = storage?.getItem(CACHE_KEY);
    const v = raw ? (JSON.parse(raw) as Partial<Appearance>) : {};
    return { family: isFamily(v.family) ? v.family : DEFAULT_FAMILY, mode: isMode(v.mode) ? v.mode : DEFAULT_MODE };
  } catch {
    return { family: DEFAULT_FAMILY, mode: DEFAULT_MODE };
  }
}

export function writeCache(a: Appearance, storage: Pick<Storage, "setItem"> | null = safeStorage()): void {
  try {
    storage?.setItem(CACHE_KEY, JSON.stringify({ family: a.family, mode: a.mode }));
  } catch {
    /* private mode / quota — the server copy still persists the choice */
  }
}

export function safeStorage(): Storage | null {
  try {
    return typeof window !== "undefined" ? window.localStorage : null;
  } catch {
    return null;
  }
}

/** Telegram accepts only #RRGGBB; anything else is ignored rather than sent. */
export function hexColor(value: string | null | undefined): string | null {
  const v = (value ?? "").trim().toLowerCase();
  return /^#[0-9a-f]{6}$/.test(v) ? v : null;
}

/**
 * Put an appearance on <html>. Returns the chrome colours (top bar / bottom bar) read from
 * the tokens, for Telegram's header, background and bottom bar.
 */
export function applyAppearance(root: HTMLElement, family: Family, scheme: Scheme): { top: string | null; bottom: string | null } {
  root.dataset.family = family;
  root.dataset.theme = scheme;
  const css = getComputedStyle(root);
  return { top: hexColor(css.getPropertyValue("--chrome-top")), bottom: hexColor(css.getPropertyValue("--chrome-bottom")) };
}

/**
 * Cross-fade an appearance change where the browser supports View Transitions (a single
 * snapshot fade, no per-element transitions); otherwise switch instantly.
 */
export function withThemeTransition(change: () => void, animate: boolean): void {
  const doc = document as Document & { startViewTransition?: (cb: () => void) => unknown };
  if (!animate || typeof doc.startViewTransition !== "function") {
    change();
    return;
  }
  try {
    document.documentElement.classList.add("theme-fade");
    const t = doc.startViewTransition(change) as { finished?: Promise<unknown> } | undefined;
    const done = () => document.documentElement.classList.remove("theme-fade");
    if (t?.finished) t.finished.then(done, done);
    else done();
  } catch {
    change();
  }
}
