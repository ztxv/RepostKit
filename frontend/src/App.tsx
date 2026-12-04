import { useQueryClient } from "@tanstack/react-query";
import { Activity, Home as HomeIcon, Library as LibraryIcon, ListOrdered, Lock, PanelLeftClose, PanelLeftOpen, Plus, RefreshCw, Settings, WifiOff } from "lucide-react";
import { lazy, Suspense, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useAddVideo } from "./components/AddVideo";
import { SheetHost } from "./components/sheet";
import { Button, Spinner } from "./components/ui";
import { ApiError, errorMessage, hasSession, signIn } from "./lib/api";
import { setTimezone } from "./lib/format";
import { NavProvider, parseDeepLink, ScreenActive, TABS, useNav, type Entry, type Route, type Tab } from "./lib/nav";
import { useBootstrap, useDashboard, useLiveSync } from "./lib/queries";
import * as tg from "./lib/telegram";
import { applyAppearance, isFamily, isMode, NAV_KEY, readCache, resolveScheme, withThemeTransition, writeCache, type Family, type Mode, type Scheme } from "./lib/theme";
import { ToastProvider } from "./lib/toast";
import type { Bootstrap } from "./lib/types";
import { Activity as ActivityScreen } from "./screens/Activity";
import { Home } from "./screens/Home";
import { Library } from "./screens/Library";
import { MediaDetail } from "./screens/MediaDetail";
import { Queue } from "./screens/Queue";
import { SettingsScreen } from "./screens/Settings";

// Secondary screens load on demand.
const CaptionsScreen = lazy(() => import("./screens/Captions").then((m) => ({ default: m.CaptionsScreen })));
const pages = () => import("./screens/SettingsPages");
const DownloadsSettings = lazy(() => pages().then((m) => ({ default: m.DownloadsSettings })));
const ContentSettings = lazy(() => pages().then((m) => ({ default: m.ContentSettings })));
const NotificationSettings = lazy(() => pages().then((m) => ({ default: m.NotificationSettings })));
const ChatSettings = lazy(() => pages().then((m) => ({ default: m.ChatSettings })));
const StorageSettings = lazy(() => pages().then((m) => ({ default: m.StorageSettings })));
const AccountsSettings = lazy(() => pages().then((m) => ({ default: m.AccountsSettings })));
const AppearanceSettings = lazy(() => import("./screens/Appearance").then((m) => ({ default: m.AppearanceSettings })));
const AutomationSettings = lazy(() => import("./screens/Automation").then((m) => ({ default: m.AutomationSettings })));
const DiagnosticsScreen = lazy(() => pages().then((m) => ({ default: m.DiagnosticsScreen })));

type Gate = { state: "booting" } | { state: "outside" } | { state: "error"; error: unknown } | { state: "ready"; startParam: string | null };

export function App() {
  const [gate, setGate] = useState<Gate>({ state: "booting" });
  const attempt = () => {
    if (!tg.insideTelegram()) {
      setGate({ state: "outside" });
      tg.ready();
      return;
    }
    setGate({ state: "booting" });
    signIn()
      .then((s) => setGate({ state: "ready", startParam: s.start_param }))
      .catch((error) => {
        setGate({ state: "error", error });
        tg.ready();
      });
  };
  useEffect(() => {
    if (hasSession() && tg.insideTelegram()) setGate({ state: "ready", startParam: null });
    else attempt();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useAppearance(null, gate.state !== "ready");

  if (gate.state === "booting") return <Splash />;
  if (gate.state === "outside")
    return (
      <FullPage icon={<img src="logo.svg" alt="" />} title="Open RepostKit in Telegram">
        <p>This app runs inside Telegram, where your account proves you're the owner. Open your RepostKit bot and tap the <b>RepostKit</b> menu button or <b>Open RepostKit</b>.</p>
      </FullPage>
    );
  if (gate.state === "error") {
    const e = gate.error;
    const forbidden = e instanceof ApiError && e.status === 403;
    const offline = e instanceof ApiError && (e.offline || e.status >= 500);
    return (
      <FullPage
        icon={forbidden ? <Badge><Lock size={28} /></Badge> : offline ? <Badge><WifiOff size={28} /></Badge> : <img src="logo.svg" alt="" />}
        title={forbidden ? "This RepostKit is private" : offline ? "Can't reach RepostKit" : "Couldn't sign you in"}
      >
        <p>{forbidden ? "Your Telegram account isn't on this bot's owner list, so its videos and settings stay hidden." : errorMessage(e)}</p>
        {!forbidden && (
          <Button variant="primary" icon={RefreshCw} onClick={attempt} style={{ marginTop: 10 }}>
            Try again
          </Button>
        )}
        {!forbidden && !offline && <p className="small" style={{ marginTop: 6 }}>If this keeps happening, close the app and open it again from the bot.</p>}
      </FullPage>
    );
  }
  return <Ready startParam={gate.startParam} />;
}

function Badge({ children }: { children: React.ReactNode }) {
  return <div className="empty-ico" style={{ width: 64, height: 64, marginBottom: 8 }}>{children}</div>;
}

function Splash() {
  return (
    <div className="fullpage" aria-busy="true">
      <div className="inner">
        <img src="logo.svg" alt="RepostKit" />
        <Spinner />
      </div>
    </div>
  );
}

function FullPage({ icon, title, children }: { icon: React.ReactNode; title: string; children: React.ReactNode }) {
  return (
    <main className="fullpage">
      <div className="inner">
        {icon}
        <h1>{title}</h1>
        {children}
      </div>
    </main>
  );
}

/** Device colour scheme (the fallback for "System" outside Telegram's own scheme). */
function deviceScheme(): Scheme {
  return window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
}

/**
 * Applies the appearance (family × resolved scheme), the motion preference and Telegram's
 * chrome colours. Before sign-in it uses the locally cached choice; afterwards the
 * server-side setting (shared across the owner's devices) is authoritative.
 */
function useAppearance(boot: Bootstrap | null, enabled = true) {
  const [, force] = useState(0);
  useEffect(() => {
    if (!enabled) return;
    const rerender = () => force((n) => n + 1);
    const unTheme = tg.onThemeChanged(rerender);
    const mq = window.matchMedia("(prefers-color-scheme: light)");
    mq.addEventListener("change", rerender);
    const unSafe = tg.watchSafeAreas();
    return () => {
      unTheme();
      unSafe();
      mq.removeEventListener("change", rerender);
    };
  }, [enabled]);
  const cached = useMemo(() => readCache(), []);
  const family: Family = isFamily(boot?.settings.theme_family) ? boot!.settings.theme_family : cached.family;
  const mode: Mode = isMode(boot?.settings.theme) ? boot!.settings.theme : cached.mode;
  const scheme = resolveScheme(mode, tg.telegramScheme(), deviceScheme());
  const reduce = !!boot?.settings.reduced_motion;
  const applied = useRef(false);
  useLayoutEffect(() => {
    if (!enabled) return;
    const root = document.documentElement;
    if (reduce) root.dataset.motion = "reduce";
    else delete root.dataset.motion;
    const changed = root.dataset.family !== family || root.dataset.theme !== scheme;
    const apply = () => {
      const chrome = applyAppearance(root, family, scheme);
      if (chrome.top) document.querySelector('meta[name="theme-color"]')?.setAttribute("content", chrome.top);
      if (chrome.top && chrome.bottom) tg.paintChrome(chrome.top, chrome.bottom);
    };
    // Startup applies instantly (theme-boot.js already painted the cached choice); later
    // changes cross-fade where supported. Never animated with reduced motion.
    const reduced = reduce || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    withThemeTransition(apply, changed && applied.current && !reduced);
    applied.current = true;
    if (boot) writeCache({ family, mode });
  }, [enabled, family, scheme, mode, reduce, boot]);
}

function useKeyboardInset() {
  useEffect(() => {
    const vv = window.visualViewport;
    if (!vv) return;
    const on = () => {
      const overlap = Math.max(0, window.innerHeight - vv.height - vv.offsetTop);
      document.documentElement.style.setProperty("--kb", `${overlap > 80 ? overlap : 0}px`);
    };
    vv.addEventListener("resize", on);
    vv.addEventListener("scroll", on);
    return () => {
      vv.removeEventListener("resize", on);
      vv.removeEventListener("scroll", on);
    };
  }, []);
}

function Ready({ startParam }: { startParam: string | null }) {
  const boot = useBootstrap(true);
  const qc = useQueryClient();
  useAppearance(boot.data ?? null);
  useKeyboardInset();
  useEffect(() => {
    if (boot.data) {
      setTimezone(boot.data.settings.timezone);
      tg.ready();
    }
  }, [boot.data]);
  useEffect(() => {
    if (boot.isError) tg.ready();
  }, [boot.isError]);
  if (boot.isError && !boot.data)
    return (
      <FullPage icon={<Badge><WifiOff size={28} /></Badge>} title="Can't reach RepostKit">
        <p>{errorMessage(boot.error)}</p>
        <Button variant="primary" icon={RefreshCw} onClick={() => qc.resetQueries({ queryKey: ["bootstrap"] })} style={{ marginTop: 10 }}>
          Try again
        </Button>
      </FullPage>
    );
  if (!boot.data) return <Splash />;
  const query = new URLSearchParams(window.location.search).get("open");
  const link = parseDeepLink(query) ?? parseDeepLink(startParam);
  return (
    <NavProvider initial={link ?? undefined}>
      <ToastProvider>
        <Shell boot={boot.data} />
      </ToastProvider>
    </NavProvider>
  );
}

const TAB_META: Record<Tab, { label: string; icon: typeof HomeIcon }> = {
  home: { label: "Home", icon: HomeIcon },
  library: { label: "Library", icon: LibraryIcon },
  queue: { label: "Queue", icon: ListOrdered },
  activity: { label: "Activity", icon: Activity },
  settings: { label: "Settings", icon: Settings },
};

/** Desktop sidebar preference (device-specific: a phone never shows the sidebar). */
function useNavCollapsed(): [boolean, (v: boolean) => void] {
  const [collapsed, setCollapsed] = useState(() => {
    try {
      return window.localStorage.getItem(NAV_KEY) === "collapsed";
    } catch {
      return false;
    }
  });
  useLayoutEffect(() => {
    const root = document.documentElement;
    if (collapsed) root.dataset.nav = "collapsed";
    else delete root.dataset.nav;
    try {
      window.localStorage.setItem(NAV_KEY, collapsed ? "collapsed" : "expanded");
    } catch {
      /* ignore */
    }
  }, [collapsed]);
  return [collapsed, setCollapsed];
}

function Shell({ boot }: { boot: Bootstrap }) {
  const nav = useNav();
  const sync = useLiveSync(true);
  const dash = useDashboard();
  const add = useAddVideo();
  const [collapsed, setCollapsed] = useNavCollapsed();
  const [visited, setVisited] = useState<Set<Tab>>(() => new Set([nav.tab]));
  useEffect(() => {
    setTimezone(boot.settings.timezone);
  }, [boot.settings.timezone]);
  useEffect(() => {
    setVisited((v) => (v.has(nav.tab) ? v : new Set([...v, nav.tab])));
  }, [nav.tab]);
  const d = dash.data;
  const counts = d?.counts;
  const badge: Partial<Record<Tab, { n?: number; cls?: string; label: string }>> = {
    library: counts?.pending ? { n: counts.pending, label: `${counts.pending} to review` } : undefined,
    queue: counts?.queued ? { n: counts.queued, cls: "quiet", label: `${counts.queued} queued` } : undefined,
    activity: counts?.failed_jobs
      ? { n: counts.failed_jobs, cls: "error", label: `${counts.failed_jobs} failed` }
      : sync.activeJobs
        ? { cls: "dot", label: "Downloads in progress" }
        : undefined,
  };
  const ok = d?.system.status !== "degraded";
  return (
    <div className="app">
      <nav className="tabbar" aria-label="Main">
        <div className="nav-head">
          <span className="nav-brand">
            <img src="logo.svg" alt="" width={28} height={28} />
            <span className="wordmark nav-text">
              Repost<b>Kit</b>
            </span>
          </span>
          <button
            type="button"
            className="nav-toggle"
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            aria-expanded={!collapsed}
            data-tip={collapsed ? "Expand sidebar" : undefined}
            onClick={() => setCollapsed(!collapsed)}
          >
            {collapsed ? <PanelLeftOpen size={18} aria-hidden /> : <PanelLeftClose size={18} aria-hidden />}
          </button>
        </div>
        <button type="button" className="nav-collect" onClick={() => add()} data-tip="Collect video" aria-label="Collect video">
          <Plus size={18} aria-hidden />
          <span className="nav-text">Collect video</span>
        </button>
        <div className="nav-section-label nav-text" aria-hidden>
          Workspace
        </div>
        {TABS.map((t) => {
          const M = TAB_META[t];
          const b = badge[t];
          const active = nav.tab === t;
          return (
            <button
              key={t}
              type="button"
              className="tab"
              aria-current={active ? "page" : undefined}
              data-tip={M.label}
              onClick={() => {
                tg.haptic.select();
                nav.switchTab(t);
              }}
            >
              <span className="tab-ico">
                <M.icon size={21} strokeWidth={active ? 2.2 : 1.8} aria-hidden />
              </span>
              <span className="tab-label">{M.label}</span>
              {b && (
                <span className={`tab-badge num ${b.cls ?? ""}`} aria-label={b.label}>
                  {b.cls === "dot" ? "" : b.n! > 99 ? "99+" : b.n}
                </span>
              )}
            </button>
          );
        })}
        <div className="nav-foot">
          <button
            type="button"
            className={`nav-status${ok ? "" : " degraded"}`}
            onClick={() => nav.push({ name: "diagnostics" })}
            data-tip={ok ? "System running" : "System needs a check"}
            aria-label={ok ? "System running — open diagnostics" : "System degraded — open diagnostics"}
          >
            <i aria-hidden />
            <span className="nav-text">{ok ? "System running" : "Needs a check"}</span>
          </button>
          <div className="nav-meta nav-text">
            <span>
              {boot.app.name} v{boot.app.version}
            </span>
          </div>
        </div>
      </nav>
      <main className="main">
        {TABS.filter((t) => visited.has(t)).map((t) =>
          nav.stacks[t].map((entry, i) => {
            const top = i === nav.stacks[t].length - 1;
            const active = t === nav.tab && top;
            return (
              <ScreenActive.Provider value={active} key={entry.key}>
                <div className="screen-slot" hidden={!active} aria-hidden={!active} inert={!active}>
                  <Suspense fallback={<div className="screen"><div className="section" style={{ paddingTop: 80, textAlign: "center" }}><Spinner /></div></div>}>
                    <ScreenFor tab={t} entry={entry} boot={boot} active={active} />
                  </Suspense>
                </div>
              </ScreenActive.Provider>
            );
          }),
        )}
      </main>
      {sync.offline && (
        <div className="netbar" role="status">
          <WifiOff size={15} /> Reconnecting…
        </div>
      )}
      <SheetHost />
    </div>
  );
}

function ScreenFor({ tab, entry, boot, active }: { tab: Tab; entry: Entry; boot: Bootstrap; active: boolean }) {
  const enter = active && entry.enter !== "none" ? entry.enter : undefined;
  const r: Route | null = entry.route;
  if (!r) {
    if (tab === "home") return <Home boot={boot} enter={enter} />;
    if (tab === "library") return <Library boot={boot} enter={enter} />;
    if (tab === "queue") return <Queue boot={boot} enter={enter} />;
    if (tab === "activity") return <ActivityScreen enter={enter} />;
    return <SettingsScreen boot={boot} enter={enter} />;
  }
  switch (r.name) {
    case "media":
      return <MediaDetail id={r.id} boot={boot} enter={enter} />;
    case "captions":
      return <CaptionsScreen enter={enter} />;
    case "downloads":
      return <DownloadsSettings enter={enter} />;
    case "content":
      return <ContentSettings enter={enter} />;
    case "notifications":
      return <NotificationSettings enter={enter} />;
    case "chat":
      return <ChatSettings enter={enter} />;
    case "storage":
      return <StorageSettings enter={enter} />;
    case "accounts":
      return <AccountsSettings boot={boot} enter={enter} />;
    case "automation":
      return <AutomationSettings enter={enter} />;
    case "appearance":
      return <AppearanceSettings boot={boot} enter={enter} />;
    case "diagnostics":
      return <DiagnosticsScreen boot={boot} enter={enter} />;
  }
}
