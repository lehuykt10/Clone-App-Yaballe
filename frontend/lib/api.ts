"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { Meta } from "./types";

export class ApiError extends Error {
  constructor(message: string, public status: number) {
    super(message);
  }
}

async function request(method: string, path: string, body?: unknown): Promise<Response> {
  let res: Response;
  try {
    res = await fetch(`/api${path}`, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("Không kết nối được máy chủ.", 0);
  }
  if (res.status === 401 && !path.startsWith("/auth/")) window.location.href = "/login";
  if (!res.ok) {
    const json = await res.json().catch(() => null);
    throw new ApiError(json?.error ?? `Máy chủ báo lỗi (${res.status}).`, res.status);
  }
  return res;
}

export async function api<T = unknown>(method: string, path: string, body?: unknown): Promise<{ data: T; meta: Meta }> {
  return (await request(method, path, body)).json();
}

export async function download(path: string, body: unknown, filename: string) {
  const blob = await (await request("POST", path, body)).blob();
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  URL.revokeObjectURL(a.href);
}

/** Load a GET endpoint. `poll(data)` returning true reloads every 2.5 seconds. */
export function useApi<T>(path: string | null, poll?: (data: T) => boolean) {
  const [state, setState] = useState<{ path: string; data: T; meta: Meta } | null>(null);
  const [error, setError] = useState("");
  const latest = useRef(path);
  latest.current = path;

  const reload = useCallback(async () => {
    if (!path) return;
    try {
      const { data, meta } = await api<T>("GET", path);
      if (latest.current !== path) return; // a newer request replaced this one
      setState({ path, data, meta });
      setError("");
    } catch (e) {
      if (latest.current === path) setError((e as Error).message);
    }
  }, [path]);

  useEffect(() => { void reload(); }, [reload]);

  const active = state !== null && !!poll?.(state.data);
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => void reload(), 2500);
    return () => clearInterval(timer);
  }, [active, reload]);

  return { data: state?.data ?? null, meta: state?.meta ?? {}, error, reload };
}

/** Run an action with busy/error/success state. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const run = useCallback(async (fn: () => Promise<string | void>) => {
    setBusy(true); setError(""); setNotice("");
    try {
      setNotice((await fn()) ?? "");
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  }, []);
  return { busy, error, notice, run };
}

export const money = (value: number | null, currency: string) =>
  value === null ? "—" : new Intl.NumberFormat("en-US", { style: "currency", currency }).format(value);

export const when = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString("vi-VN", { dateStyle: "short", timeStyle: "short" }) : "—";
