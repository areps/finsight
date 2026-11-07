"use client";

import { useCallback, useEffect, useRef, useState } from "react";

export type Problem = { code: string; detail: string; status: number; errors?: { field: string; message: string }[]; retry_after?: number };

export class ApiError extends Error {
  problem: Problem;
  constructor(p: Problem) {
    super(p.detail);
    this.problem = p;
  }
}

function cookie(name: string): string | null {
  const m = document.cookie.match(new RegExp(`(?:^|; )${name}=([^;]*)`));
  return m ? decodeURIComponent(m[1]) : null;
}

async function ensureCsrf(): Promise<string> {
  let t = cookie("finsight_csrf");
  if (!t) {
    const r = await fetch("/api/v1/auth/csrf", { credentials: "same-origin" });
    t = (await r.json()).csrf_token as string;
  }
  return t;
}

export async function api<T = any>(path: string, init: { method?: string; body?: unknown; idempotent?: boolean; _retried?: boolean } = {}): Promise<T> {
  const method = init.method || "GET";
  const headers: Record<string, string> = { Accept: "application/json" };
  if (method !== "GET") {
    headers["Content-Type"] = "application/json";
    headers["X-CSRF-Token"] = await ensureCsrf();
    if (init.idempotent) headers["Idempotency-Key"] = crypto.randomUUID();
  }
  const r = await fetch(`/api/v1${path}`, {
    method,
    headers,
    credentials: "same-origin",
    body: init.body === undefined ? undefined : JSON.stringify(init.body),
  });
  if (r.status === 204) return undefined as T;
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    if (r.status === 401 && !path.startsWith("/auth/login") && typeof window !== "undefined") {
      if (!window.location.pathname.startsWith("/login")) window.location.href = "/login";
    }
    if (r.status === 403 && data.code === "csrf_failed") {
      document.cookie = "finsight_csrf=; Max-Age=0; path=/";
      if (!init._retried) return api<T>(path, { ...init, _retried: true }); // stale token: refresh once
    }
    throw new ApiError({ status: r.status, code: data.code || "error", detail: data.detail || "Something went wrong.", ...data });
  }
  return data as T;
}

/** Multipart upload (documents). The browser sets the multipart boundary; CSRF as for every write. */
export async function upload<T = any>(path: string, form: FormData): Promise<T> {
  const r = await fetch(`/api/v1${path}`, {
    method: "POST",
    headers: { Accept: "application/json", "X-CSRF-Token": await ensureCsrf() },
    credentials: "same-origin",
    body: form,
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new ApiError({ status: r.status, code: data.code || "error", detail: data.detail || "Upload failed.", ...data });
  return data as T;
}

export function useApi<T = any>(path: string | null) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(!!path);
  const latest = useRef(0);
  const reload = useCallback(async () => {
    if (!path) return;
    const mine = ++latest.current; // only the most recent request may update the screen
    setLoading(true);
    try {
      const out = await api<T>(path);
      if (mine !== latest.current) return; // a newer request (e.g. another month) superseded this one
      setData(out);
      setError(null);
    } catch (e) {
      if (mine === latest.current) setError(e as ApiError);
    } finally {
      if (mine === latest.current) setLoading(false);
    }
  }, [path]);
  useEffect(() => {
    reload();
  }, [reload]);
  return { data, error, loading, reload, setData };
}
