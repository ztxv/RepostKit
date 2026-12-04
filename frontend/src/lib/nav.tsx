// Centralised navigation: one stack per tab, a sheet layer on top, and the Telegram
// BackButton wired to "close the top sheet, else pop the stack, else go Home".

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { haptic, hasNativeBack, setBackButton } from "./telegram";

export type Tab = "home" | "library" | "queue" | "activity" | "settings";
export const TABS: Tab[] = ["home", "library", "queue", "activity", "settings"];

export type Route =
  | { name: "media"; id: number }
  | { name: "captions" }
  | { name: "notifications" }
  | { name: "storage" }
  | { name: "accounts" }
  | { name: "diagnostics" }
  | { name: "downloads" }
  | { name: "content" }
  | { name: "chat" }
  | { name: "automation" }
  | { name: "appearance" };

export interface Entry {
  key: string;
  route: Route | null; // null = the tab's root screen
  enter: "push" | "pop" | "tab" | "none";
}

export interface SheetSpec {
  id: number;
  render: (close: () => void) => ReactNode;
  onClose?: () => void;
  closing?: boolean;
}

interface NavState {
  tab: Tab;
  stacks: Record<Tab, Entry[]>;
}

interface NavApi {
  tab: Tab;
  stacks: Record<Tab, Entry[]>;
  sheets: SheetSpec[];
  switchTab(tab: Tab): void;
  push(route: Route): void;
  pop(): void;
  back(): void;
  openSheet(render: SheetSpec["render"], onClose?: () => void): number;
  closeSheet(id?: number): void;
  canGoBack: boolean;
}

const NavContext = createContext<NavApi | null>(null);
let keySeq = 0;
const nextKey = () => `e${++keySeq}`;

function rootStacks(): Record<Tab, Entry[]> {
  const s = {} as Record<Tab, Entry[]>;
  for (const t of TABS) s[t] = [{ key: `root-${t}`, route: null, enter: "none" }];
  return s;
}

export function NavProvider({ children, initial }: { children: ReactNode; initial?: { tab?: Tab; route?: Route } }) {
  const [state, setState] = useState<NavState>(() => {
    const stacks = rootStacks();
    const tab = initial?.tab ?? "home";
    if (initial?.route) stacks[tab] = [...stacks[tab], { key: nextKey(), route: initial.route, enter: "none" }];
    return { tab, stacks };
  });
  const [sheets, setSheets] = useState<SheetSpec[]>([]);
  const sheetsRef = useRef(sheets);
  sheetsRef.current = sheets;
  const stateRef = useRef(state);
  stateRef.current = state;

  const closeSheet = useCallback((id?: number) => {
    const list = sheetsRef.current;
    const target = id === undefined ? list[list.length - 1] : list.find((s) => s.id === id);
    if (!target || target.closing) return;
    setSheets((cur) => cur.map((s) => (s.id === target.id ? { ...s, closing: true } : s)));
    window.setTimeout(() => {
      setSheets((cur) => cur.filter((s) => s.id !== target.id));
      target.onClose?.();
    }, 190);
  }, []);

  const openSheet = useCallback((render: SheetSpec["render"], onClose?: () => void) => {
    const id = ++keySeq;
    setSheets((cur) => [...cur, { id, render, onClose }]);
    return id;
  }, []);

  const switchTab = useCallback((tab: Tab) => {
    setSheets([]);
    setState((s) => {
      if (s.tab === tab) {
        // Re-selecting the active tab returns to its root.
        if (s.stacks[tab].length === 1) return s;
        return { ...s, stacks: { ...s.stacks, [tab]: [{ ...s.stacks[tab][0], enter: "pop" }] } };
      }
      const stack = s.stacks[tab];
      const top = stack[stack.length - 1];
      return {
        tab,
        stacks: { ...s.stacks, [tab]: [...stack.slice(0, -1), { ...top, enter: "tab" }] },
      };
    });
  }, []);

  const push = useCallback((route: Route) => {
    setState((s) => ({
      ...s,
      stacks: { ...s.stacks, [s.tab]: [...s.stacks[s.tab], { key: nextKey(), route, enter: "push" }] },
    }));
  }, []);

  const pop = useCallback(() => {
    setState((s) => {
      const stack = s.stacks[s.tab];
      if (stack.length <= 1) return s;
      const rest = stack.slice(0, -1);
      rest[rest.length - 1] = { ...rest[rest.length - 1], enter: "pop" };
      return { ...s, stacks: { ...s.stacks, [s.tab]: rest } };
    });
  }, []);

  const back = useCallback(() => {
    const open = sheetsRef.current.filter((s) => !s.closing);
    if (open.length) {
      closeSheet(open[open.length - 1].id);
      return;
    }
    const s = stateRef.current;
    if (s.stacks[s.tab].length > 1) {
      haptic.tap("light");
      pop();
    } else if (s.tab !== "home") {
      switchTab("home");
    }
  }, [closeSheet, pop, switchTab]);

  const openSheets = sheets.filter((s) => !s.closing).length;
  const canGoBack = openSheets > 0 || state.stacks[state.tab].length > 1 || state.tab !== "home";

  // Telegram BackButton mirrors in-app back availability.
  useEffect(() => {
    setBackButton(canGoBack ? back : null);
  }, [canGoBack, back]);
  useEffect(() => () => setBackButton(null), []);

  // Escape closes sheets / goes back on desktop browsers.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (sheetsRef.current.some((s) => !s.closing)) {
        e.preventDefault();
        back();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [back]);

  const value = useMemo<NavApi>(
    () => ({
      tab: state.tab,
      stacks: state.stacks,
      sheets,
      switchTab,
      push,
      pop,
      back,
      openSheet,
      closeSheet,
      canGoBack,
    }),
    [state, sheets, switchTab, push, pop, back, openSheet, closeSheet, canGoBack],
  );
  return <NavContext.Provider value={value}>{children}</NavContext.Provider>;
}

export function useNav(): NavApi {
  const ctx = useContext(NavContext);
  if (!ctx) throw new Error("useNav outside NavProvider");
  return ctx;
}

/** Whether an in-app back arrow should be drawn (Telegram shows its own native one). */
export function showInlineBack(): boolean {
  return !hasNativeBack();
}

// Tells a screen whether it's the visible one (hidden screens stay mounted to keep state).
export const ScreenActive = createContext(true);
export function useScreenActive(): boolean {
  return useContext(ScreenActive);
}

/** Parse a deep link: "?open=media-12" / Telegram start_param "media-12" / "queue". */
export function parseDeepLink(value: string | null | undefined): { tab?: Tab; route?: Route } | null {
  if (!value) return null;
  const v = value.trim().toLowerCase();
  const m = /^media-(\d{1,12})$/.exec(v);
  if (m) return { tab: "library", route: { name: "media", id: Number(m[1]) } };
  if ((TABS as string[]).includes(v)) return { tab: v as Tab };
  return null;
}
