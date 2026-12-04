// Data hooks (TanStack Query). The server is the single source of truth: after any
// mutation the affected queries are invalidated, and /api/sync revisions invalidate
// everything visible when something changed elsewhere (e.g. in the Telegram bot).

import {
  QueryClient,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { ApiError, get, patch, post, put } from "./api";
import type {
  AccountsData,
  Action,
  Activity,
  AutomationData,
  Bootstrap,
  CaptionsData,
  Dashboard,
  DiagnosticsData,
  MediaDetail,
  MediaPage,
  PublishInfo,
  QueueData,
  SettingsData,
  StorageData,
} from "./types";

export function makeQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 15_000,
        gcTime: 10 * 60_000,
        refetchOnWindowFocus: false,
        retry: (count, err) => {
          if (err instanceof ApiError && err.status >= 400 && err.status < 500) return false;
          return count < 2;
        },
        retryDelay: (n) => Math.min(800 * 2 ** n, 5000),
      },
      mutations: { retry: false },
    },
  });
}

export const keys = {
  bootstrap: ["bootstrap"] as const,
  sync: ["sync"] as const,
  dashboard: ["dashboard"] as const,
  media: (f: LibraryFilter) => ["media", f] as const,
  mediaAll: ["media"] as const,
  detail: (id: number) => ["detail", id] as const,
  publish: (id: number) => ["publish", id] as const,
  queue: ["queue"] as const,
  activity: ["activity"] as const,
  job: (id: number) => ["job", id] as const,
  captions: ["captions"] as const,
  settings: ["settings"] as const,
  storage: ["storage"] as const,
  accounts: ["accounts"] as const,
  diagnostics: ["diagnostics"] as const,
  automation: ["automation"] as const,
};

export interface LibraryFilter {
  status: string;
  platform: string;
  q: string;
  sort: "new" | "old";
}

export const useBootstrap = (enabled: boolean) =>
  useQuery({ queryKey: keys.bootstrap, queryFn: () => get<Bootstrap>("api/bootstrap"), enabled, staleTime: 60_000 });

export const useDashboard = () => useQuery({ queryKey: keys.dashboard, queryFn: () => get<Dashboard>("api/dashboard") });

export function useLibrary(f: LibraryFilter) {
  return useInfiniteQuery({
    queryKey: keys.media(f),
    initialPageParam: 0,
    queryFn: ({ pageParam }) => {
      const p = new URLSearchParams({ status: f.status, platform: f.platform, sort: f.sort, limit: "24", offset: String(pageParam) });
      if (f.q) p.set("q", f.q);
      return get<MediaPage>(`api/media?${p}`);
    },
    getNextPageParam: (last) => last.next_offset ?? undefined,
  });
}

export const useDetail = (id: number) =>
  useQuery({
    queryKey: keys.detail(id),
    queryFn: () => get<MediaDetail>(`api/media/${id}`),
    // Follow a running Instagram publication until the backend reports its outcome.
    refetchInterval: (q) => (q.state.data?.publishing_open ? 3000 : false),
  });

export const usePublishInfo = (id: number, enabled: boolean) =>
  useQuery({ queryKey: keys.publish(id), queryFn: () => get<PublishInfo>(`api/media/${id}/publish`), enabled });

export const useQueue = () => useQuery({ queryKey: keys.queue, queryFn: () => get<QueueData>("api/queue") });
export const useActivity = () => useQuery({ queryKey: keys.activity, queryFn: () => get<Activity>("api/activity") });
export const useCaptions = () => useQuery({ queryKey: keys.captions, queryFn: () => get<CaptionsData>("api/captions") });
export const useSettings = () => useQuery({ queryKey: keys.settings, queryFn: () => get<SettingsData>("api/settings") });
export const useStorage = () => useQuery({ queryKey: keys.storage, queryFn: () => get<StorageData>("api/storage") });
export const useAccounts = () => useQuery({ queryKey: keys.accounts, queryFn: () => get<AccountsData>("api/accounts") });
export const useAutomation = () => useQuery({ queryKey: keys.automation, queryFn: () => get<AutomationData>("api/automation") });

/** Run an automation request; refreshes the automation page, queue, home and the video. */
export function useAutomationMutation<V>(fn: (v: V) => Promise<unknown>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: (data) => {
      const d = data as Partial<AutomationData> & Partial<MediaDetail>;
      if (d && "status" in d && d.options) qc.setQueryData(keys.automation, data);
      if (d && typeof d.id === "number" && "actions" in d) qc.setQueryData(keys.detail(d.id), data);
      void qc.invalidateQueries({ queryKey: keys.automation });
      invalidateMedia(qc, typeof d?.id === "number" ? d.id : undefined);
    },
  });
}

export const useDiagnostics = () =>
  useQuery({ queryKey: keys.diagnostics, queryFn: () => get<DiagnosticsData>("api/diagnostics"), staleTime: 30_000 });

/** Refresh every list that might show a video after it changed. */
export function invalidateMedia(qc: QueryClient, id?: number) {
  void qc.invalidateQueries({ queryKey: keys.mediaAll });
  void qc.invalidateQueries({ queryKey: keys.dashboard });
  void qc.invalidateQueries({ queryKey: keys.queue });
  if (id !== undefined) void qc.invalidateQueries({ queryKey: keys.detail(id) });
}

export function useMediaAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, action }: { id: number; action: Action }) => post<MediaDetail>(`api/media/${id}/action`, { action }),
    onSuccess: (data) => {
      qc.setQueryData(keys.detail(data.id), data);
      invalidateMedia(qc, data.id);
    },
  });
}

export function useSettingsMutation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (changes: Record<string, unknown>) => patch<SettingsData>("api/settings", changes),
    onMutate: async (changes) => {
      // Preferences are safe to apply optimistically: they're reversible and validated server-side.
      await qc.cancelQueries({ queryKey: keys.settings });
      const prev = qc.getQueryData<SettingsData>(keys.settings);
      if (prev) qc.setQueryData(keys.settings, { ...prev, values: { ...prev.values, ...changes } });
      const boot = qc.getQueryData<Bootstrap>(keys.bootstrap);
      if (boot) {
        const ui = { ...boot.settings } as Record<string, unknown>;
        for (const [k, v] of Object.entries(changes)) if (k in ui) ui[k] = v;
        qc.setQueryData(keys.bootstrap, { ...boot, settings: ui });
      }
      return { prev, boot };
    },
    onError: (_e, _v, ctx) => {
      if (ctx?.prev) qc.setQueryData(keys.settings, ctx.prev);
      if (ctx?.boot) qc.setQueryData(keys.bootstrap, ctx.boot);
    },
    onSuccess: (data) => {
      qc.setQueryData(keys.settings, data);
      const boot = qc.getQueryData<Bootstrap>(keys.bootstrap);
      if (boot) {
        const v = data.values;
        qc.setQueryData(keys.bootstrap, {
          ...boot,
          settings: {
            interface_mode: v.interface_mode,
            theme: v.theme,
            theme_family: v.theme_family,
            reduced_motion: v.reduced_motion,
            library_view: v.library_view,
            timezone: v.timezone,
            video_save_method: v.video_save_method,
          },
        });
      }
    },
  });
}

export function useCaptionSave(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (caption: string) => put<MediaDetail>(`api/media/${id}/caption`, { caption }),
    onSuccess: (data) => {
      qc.setQueryData(keys.detail(id), data);
      invalidateMedia(qc);
    },
  });
}

// ---- live sync ------------------------------------------------------------------------

interface SyncData {
  rev: string;
  active_jobs: number;
  server_time: string;
}

/**
 * Adaptive polling of a tiny revision endpoint: every 1.5 s while downloads run, 5 s
 * otherwise, paused while the app is hidden. When the revision changes, visible data is
 * refetched. Returns connection health for the "reconnecting" indicator.
 */
export function useLiveSync(enabled: boolean): { offline: boolean; activeJobs: number } {
  const qc = useQueryClient();
  const last = useRef<string | null>(null);
  const [visible, setVisible] = useState(() => document.visibilityState !== "hidden");
  useEffect(() => {
    const on = () => setVisible(document.visibilityState !== "hidden");
    document.addEventListener("visibilitychange", on);
    return () => document.removeEventListener("visibilitychange", on);
  }, []);
  const q = useQuery({
    queryKey: keys.sync,
    queryFn: () => get<SyncData>("api/sync"),
    enabled: enabled && visible,
    refetchInterval: (query) => ((query.state.data?.active_jobs ?? 0) > 0 ? 1500 : 5000),
    refetchIntervalInBackground: false,
    retry: false,
    staleTime: 0,
  });
  const rev = q.data?.rev;
  useEffect(() => {
    if (!rev) return;
    if (last.current !== null && last.current !== rev) {
      void qc.invalidateQueries({ predicate: (query) => query.queryKey[0] !== "sync" && query.queryKey[0] !== "bootstrap" });
    }
    last.current = rev;
  }, [rev, qc]);
  // Coming back to the app: refresh right away.
  useEffect(() => {
    if (visible && enabled) void qc.invalidateQueries({ queryKey: keys.sync });
  }, [visible, enabled, qc]);
  const offline = q.isError && q.failureCount >= 0 && !!q.error && (q.error as ApiError).status !== 401;
  return { offline, activeJobs: q.data?.active_jobs ?? 0 };
}
