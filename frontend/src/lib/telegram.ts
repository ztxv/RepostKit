// Thin, defensive wrapper around Telegram.WebApp. Every call checks that the running
// Telegram client supports it (WebApp.isVersionAtLeast) so older clients never throw.

type Haptic = "light" | "medium" | "heavy" | "rigid" | "soft";
type Notice = "success" | "warning" | "error";

interface TgBackButton {
  show(): void;
  hide(): void;
  onClick(fn: () => void): void;
  offClick(fn: () => void): void;
}

interface TgWebApp {
  initData: string;
  version: string;
  platform: string;
  colorScheme: "light" | "dark";
  themeParams: Record<string, string>;
  isExpanded?: boolean;
  BackButton?: TgBackButton;
  HapticFeedback?: {
    impactOccurred(style: Haptic): void;
    notificationOccurred(type: Notice): void;
    selectionChanged(): void;
  };
  isVersionAtLeast?(v: string): boolean;
  ready(): void;
  expand(): void;
  close(): void;
  onEvent(event: string, fn: (...args: unknown[]) => void): void;
  offEvent(event: string, fn: (...args: unknown[]) => void): void;
  setHeaderColor?(color: string): void;
  setBackgroundColor?(color: string): void;
  setBottomBarColor?(color: string): void;
  enableClosingConfirmation?(): void;
  disableClosingConfirmation?(): void;
  disableVerticalSwipes?(): void;
  openLink?(url: string, opts?: { try_instant_view?: boolean }): void;
  downloadFile?(params: { url: string; file_name: string }, cb?: (accepted: boolean) => void): void;
  showConfirm?(message: string, cb: (ok: boolean) => void): void;
  safeAreaInset?: { top: number; bottom: number; left: number; right: number };
  contentSafeAreaInset?: { top: number; bottom: number; left: number; right: number };
}

declare global {
  interface Window {
    Telegram?: { WebApp?: TgWebApp };
  }
}

export function webApp(): TgWebApp | null {
  const wa = window.Telegram?.WebApp;
  // The official script defines WebApp even in a normal browser; initData is only present
  // when actually launched from Telegram.
  return wa && typeof wa.initData === "string" ? wa : null;
}

export function initData(): string {
  return webApp()?.initData ?? "";
}

export function insideTelegram(): boolean {
  return initData().length > 0;
}

export function supports(version: string): boolean {
  const wa = webApp();
  if (!wa || !insideTelegram()) return false;
  try {
    return wa.isVersionAtLeast ? wa.isVersionAtLeast(version) : false;
  } catch {
    return false;
  }
}

function safe(fn: () => void): void {
  try {
    fn();
  } catch {
    /* unsupported in this client — ignore */
  }
}

// ---- lifecycle ------------------------------------------------------------------------

let readyCalled = false;
export function ready(): void {
  const wa = webApp();
  if (!wa || readyCalled) return;
  readyCalled = true;
  safe(() => wa.ready());
  safe(() => wa.expand());
  if (supports("7.7")) safe(() => wa.disableVerticalSwipes?.());
}

export function closeApp(): void {
  safe(() => webApp()?.close());
}

// ---- theme ----------------------------------------------------------------------------

export function telegramScheme(): "light" | "dark" | null {
  const wa = webApp();
  if (!wa || !insideTelegram()) return null;
  return wa.colorScheme === "light" ? "light" : "dark";
}

export function onThemeChanged(fn: () => void): () => void {
  const wa = webApp();
  if (!wa) return () => {};
  const handler = () => fn();
  safe(() => wa.onEvent("themeChanged", handler));
  return () => safe(() => wa.offEvent("themeChanged", handler));
}

export function paintChrome(bg: string, bar: string): void {
  const wa = webApp();
  if (!wa || !insideTelegram()) return;
  if (supports("6.1")) {
    safe(() => wa.setHeaderColor?.(bg));
    safe(() => wa.setBackgroundColor?.(bg));
  }
  if (supports("7.10")) safe(() => wa.setBottomBarColor?.(bar));
}

// ---- safe areas -----------------------------------------------------------------------

export function watchSafeAreas(): () => void {
  const wa = webApp();
  if (!wa || !insideTelegram()) return () => {};
  const apply = () => {
    const root = document.documentElement.style;
    const s = wa.safeAreaInset;
    const c = wa.contentSafeAreaInset;
    if (s) {
      root.setProperty("--tg-safe-area-inset-top", `${s.top || 0}px`);
      root.setProperty("--tg-safe-area-inset-bottom", `${s.bottom || 0}px`);
    }
    if (c) root.setProperty("--tg-content-safe-area-inset-top", `${c.top || 0}px`);
  };
  apply();
  if (!supports("8.0")) return () => {};
  safe(() => wa.onEvent("safeAreaChanged", apply));
  safe(() => wa.onEvent("contentSafeAreaChanged", apply));
  return () => {
    safe(() => wa.offEvent("safeAreaChanged", apply));
    safe(() => wa.offEvent("contentSafeAreaChanged", apply));
  };
}

// ---- back button ----------------------------------------------------------------------

let backHandler: (() => void) | null = null;
export function setBackButton(handler: (() => void) | null): void {
  const wa = webApp();
  const bb = wa?.BackButton;
  if (!bb || !supports("6.1")) return;
  if (backHandler) safe(() => bb.offClick(backHandler!));
  backHandler = handler;
  if (handler) {
    safe(() => bb.onClick(handler));
    safe(() => bb.show());
  } else {
    safe(() => bb.hide());
  }
}

export function hasNativeBack(): boolean {
  return supports("6.1") && !!webApp()?.BackButton;
}

// ---- haptics --------------------------------------------------------------------------

export const haptic = {
  tap(style: Haptic = "light") {
    if (supports("6.1")) safe(() => webApp()?.HapticFeedback?.impactOccurred(style));
  },
  select() {
    if (supports("6.1")) safe(() => webApp()?.HapticFeedback?.selectionChanged());
  },
  notify(type: Notice) {
    if (supports("6.1")) safe(() => webApp()?.HapticFeedback?.notificationOccurred(type));
  },
};

// ---- closing confirmation (unsaved edits) ---------------------------------------------

let guards = 0;
export function guardClose(on: boolean): void {
  const wa = webApp();
  guards = Math.max(0, guards + (on ? 1 : -1));
  if (!wa || !supports("6.2")) return;
  if (guards > 0) safe(() => wa.enableClosingConfirmation?.());
  else safe(() => wa.disableClosingConfirmation?.());
}

// ---- links & files --------------------------------------------------------------------

export function openExternal(url: string): void {
  const wa = webApp();
  if (wa && insideTelegram() && wa.openLink) {
    safe(() => wa.openLink!(url));
    return;
  }
  window.open(url, "_blank", "noopener,noreferrer");
}

export function canDownloadFile(): boolean {
  return supports("8.0") && typeof webApp()?.downloadFile === "function";
}

/** Ask Telegram to download a file. Resolves to false when unavailable or declined. */
export function downloadFile(absoluteUrl: string, fileName: string): Promise<boolean> {
  return new Promise((resolve) => {
    const wa = webApp();
    if (!wa?.downloadFile || !canDownloadFile()) return resolve(false);
    try {
      wa.downloadFile({ url: absoluteUrl, file_name: fileName }, (accepted) => resolve(!!accepted));
    } catch {
      resolve(false);
    }
  });
}

export function platformName(): string {
  return webApp()?.platform ?? "web";
}
