// API client. Paths are relative ("api/...") so the app works under any base path.
// The session token lives in sessionStorage only for the lifetime of the WebView.

import { initData } from "./telegram";

export class ApiError extends Error {
  status: number;
  code: string;
  extra: Record<string, unknown>;
  constructor(status: number, code: string, message: string, extra: Record<string, unknown> = {}) {
    super(message);
    this.status = status;
    this.code = code;
    this.extra = extra;
  }
  get offline(): boolean {
    return this.code === "network";
  }
}

const TOKEN_KEY = "rk.session";
let token: string | null = null;
try {
  token = sessionStorage.getItem(TOKEN_KEY);
} catch {
  token = null;
}

function storeToken(value: string | null): void {
  token = value;
  try {
    if (value) sessionStorage.setItem(TOKEN_KEY, value);
    else sessionStorage.removeItem(TOKEN_KEY);
  } catch {
    /* storage unavailable: keep in memory */
  }
}

export interface SessionInfo {
  token: string;
  expires_at: string;
  user: { id: number; first_name: string };
  start_param: string | null;
}

let signingIn: Promise<SessionInfo> | null = null;

export function signIn(): Promise<SessionInfo> {
  if (signingIn) return signingIn;
  signingIn = (async () => {
    const data = initData();
    if (!data) throw new ApiError(401, "no_launch_data", "Open RepostKit from Telegram.");
    const res = await raw<SessionInfo>("POST", "api/auth/session", { init_data: data }, false);
    storeToken(res.token);
    return res;
  })().finally(() => {
    signingIn = null;
  });
  return signingIn;
}

export function hasSession(): boolean {
  return !!token;
}

async function raw<T>(method: string, path: string, body?: unknown, auth = true): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (auth && token) headers.Authorization = `Bearer ${token}`;
  let res: Response;
  try {
    res = await fetch(path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: "omit",
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, "network", "Can't reach RepostKit. Check your connection.");
  }
  let payload: unknown = null;
  const text = await res.text();
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = null;
    }
  }
  if (!res.ok) {
    const err = (payload as { error?: { code?: string; message?: string } } | null)?.error;
    const { code, message, ...extra } = (err ?? {}) as Record<string, unknown>;
    throw new ApiError(
      res.status,
      typeof code === "string" ? code : `http_${res.status}`,
      typeof message === "string" ? message : friendlyStatus(res.status),
      extra,
    );
  }
  return payload as T;
}

function friendlyStatus(status: number): string {
  if (status === 502 || status === 503 || status === 504)
    return "RepostKit isn't responding. Is the bot running?";
  if (status === 429) return "Too many requests. Wait a moment and try again.";
  return "Something went wrong. Please try again.";
}

/** Authenticated request; re-signs in once (with the same launch data) if the session expired. */
export async function api<T>(method: string, path: string, body?: unknown): Promise<T> {
  if (!token) await signIn();
  try {
    return await raw<T>(method, path, body);
  } catch (e) {
    if (e instanceof ApiError && e.status === 401 && e.code === "unauthorized") {
      storeToken(null);
      await signIn();
      return raw<T>(method, path, body);
    }
    throw e;
  }
}

export const get = <T>(path: string) => api<T>("GET", path);
export const post = <T>(path: string, body: unknown = {}) => api<T>("POST", path, body);
export const put = <T>(path: string, body: unknown) => api<T>("PUT", path, body);
export const patch = <T>(path: string, body: unknown) => api<T>("PATCH", path, body);
export const del = <T>(path: string) => api<T>("DELETE", path);

export function errorMessage(e: unknown): string {
  if (e instanceof ApiError) return e.message;
  return "Something went wrong. Please try again.";
}

/** Absolute URL for a relative signed media path (needed for Telegram downloadFile). */
export function absolute(path: string): string {
  return new URL(path, document.baseURI).toString();
}
