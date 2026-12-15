import type { ApiErrorBody } from "./types";

export const CSRF_COOKIE_NAME = "bp_csrf";
export const CSRF_HEADER_NAME = "X-CSRF-Token";

export function readCookie(name: string, cookieString?: string): string | null {
  const source = cookieString ?? (typeof document !== "undefined" ? document.cookie : "");
  if (!source) return null;
  for (const part of source.split(";")) {
    const idx = part.indexOf("=");
    if (idx === -1) continue;
    const key = part.slice(0, idx).trim();
    if (key === name) {
      try {
        return decodeURIComponent(part.slice(idx + 1).trim());
      } catch {
        return part.slice(idx + 1).trim();
      }
    }
  }
  return null;
}

export class ApiRequestError extends Error {
  status: number;
  code: string;
  details: unknown;
  constructor(status: number, code: string, message: string, details?: unknown) {
    super(message);
    this.name = "ApiRequestError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export async function apiRequest<T>(
  path: string,
  options: { method?: string; body?: unknown; csrf?: boolean } = {},
): Promise<T> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  if (options.csrf) {
    const token = readCookie(CSRF_COOKIE_NAME);
    if (token) headers[CSRF_HEADER_NAME] = token;
  }
  const res = await fetch(path, {
    method,
    headers,
    credentials: "include",
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
  });
  let data: unknown = null;
  const text = await res.text();
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }
  if (!res.ok) {
    const err = (data as ApiErrorBody | null)?.error;
    const details = err?.details;
    let message = err?.message ?? `请求失败（HTTP ${res.status}）`;
    if (details && typeof details === "object" && Array.isArray((details as { blockers?: unknown }).blockers)) {
      const blockers = (details as { blockers: Array<{ code?: string; message?: string }> }).blockers;
      const lines = blockers.map((b) => b.message || b.code).filter(Boolean);
      if (lines.length) message = `${message}：${lines.join("；")}`;
    }
    throw new ApiRequestError(res.status, err?.code ?? "UNKNOWN_ERROR", message, details);
  }
  return data as T;
}
