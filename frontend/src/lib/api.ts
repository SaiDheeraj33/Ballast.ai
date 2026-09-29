import type { Session } from "./types";

const BASE = "/api/v1";

export class ApiError extends Error {
  status: number;
  code: string;
  details: any;
  requestId?: string;
  constructor(status: number, code: string, message: string, details?: any, requestId?: string) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
    this.requestId = requestId;
  }
}

let accessToken: string | null = null;
let refreshing: Promise<Session | null> | null = null;
let onSession: ((s: Session | null) => void) | null = null;

export function setAccessToken(token: string | null) {
  accessToken = token;
}
export function getAccessToken() {
  return accessToken;
}
export function registerSessionListener(fn: (s: Session | null) => void) {
  onSession = fn;
}

export async function refreshSession(): Promise<Session | null> {
  if (!refreshing) {
    refreshing = (async () => {
      try {
        const res = await fetch(`${BASE}/auth/refresh`, { method: "POST", credentials: "include" });
        if (!res.ok) return null;
        const session = (await res.json()) as Session;
        accessToken = session.access_token;
        onSession?.(session);
        return session;
      } catch {
        return null;
      } finally {
        setTimeout(() => (refreshing = null), 0);
      }
    })();
  }
  return refreshing;
}

interface RequestOptions {
  method?: string;
  body?: any;
  headers?: Record<string, string>;
  form?: FormData;
  retryOn401?: boolean;
}

export async function api<T = any>(path: string, opts: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = { ...(opts.headers || {}) };
  if (accessToken) headers["Authorization"] = `Bearer ${accessToken}`;
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  const res = await fetch(`${BASE}${path}`, {
    method: opts.method || (body ? "POST" : "GET"),
    headers,
    body,
    credentials: "include",
  });
  if (res.status === 401 && opts.retryOn401 !== false && !path.startsWith("/auth/")) {
    const session = await refreshSession();
    if (session) return api<T>(path, { ...opts, retryOn401: false });
    onSession?.(null);
  }
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  const data = text ? JSON.parse(text) : undefined;
  if (!res.ok) {
    const err = data?.error || {};
    throw new ApiError(res.status, err.code || "error", err.message || res.statusText, err.details, err.request_id);
  }
  return data as T;
}

export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    if (Array.isArray(err.details) && err.details.length) {
      return `${err.message}: ${err.details
        .slice(0, 3)
        .map((d: any) => `${d.path ? d.path + " - " : ""}${d.message}`)
        .join("; ")}`;
    }
    return err.message;
  }
  return err instanceof Error ? err.message : String(err);
}
