import { getActor, getApiKey, getBaseUrl } from "./settings";
import type { ValidationIssue } from "./types";

/** Error shape of the backend: {"detail": {"code", "message", "issues"?, "current_revision"?}} (api-design.md section 1). */
export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public issues: ValidationIssue[] = [],
    public currentRevision?: number,
  ) { super(message); }
  get isRevisionConflict() { return this.status === 409 && this.code === "revision_conflict"; }
  get isUnauthorized() { return this.status === 401; }
  /** First issue message for a form field path ("amount", "items[0].amount"). */
  fieldError(path: string) { return this.issues.find((i) => i.path === path)?.message; }
}

type Query = Record<string, string | number | boolean | undefined | null>;
interface Options { body?: unknown; query?: Query; auth?: boolean }

export function buildUrl(path: string, query?: Query) {
  const qs = new URLSearchParams();
  Object.entries(query ?? {}).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== "") qs.set(k, String(v)); });
  const s = qs.toString();
  return `${getBaseUrl()}/api${path}${s ? `?${s}` : ""}`;
}

export async function request<T>(method: string, path: string, opts: Options = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (opts.auth !== false) {
    const key = getApiKey();
    if (!key) throw new ApiError(0, "client.no_api_key", "No API key is configured. Open Settings and enter the shared API key.");
    headers["X-API-Key"] = key; // header only: never in the URL or body
  }
  const actor = getActor();
  if (actor && method !== "GET") headers["X-Actor"] = actor; // unverified free text (Phase 1)
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";

  let res: Response;
  try {
    res = await fetch(buildUrl(path, opts.query), { method, headers, body: opts.body === undefined ? undefined : JSON.stringify(opts.body) });
  } catch {
    throw new ApiError(0, "client.network", "Cannot reach the backend. Check the API base URL in Settings and that the server is running.");
  }
  if (res.status === 204) return undefined as T;
  let data: any = null;
  try { data = await res.json(); } catch { /* non-JSON body */ }
  if (!res.ok) {
    const d = data?.detail;
    if (d && typeof d === "object") throw new ApiError(res.status, d.code ?? "error", d.message ?? res.statusText, d.issues ?? [], d.current_revision);
    throw new ApiError(res.status, "error", typeof d === "string" ? d : res.statusText || `HTTP ${res.status}`);
  }
  return data as T;
}

/** Authenticated file download. The API key travels in a header, so a plain link cannot be used (the key must never be in a URL). */
export async function requestFile(path: string, query?: Query, fallbackName = "download"): Promise<{ blob: Blob; filename: string }> {
  const key = getApiKey();
  if (!key) throw new ApiError(0, "client.no_api_key", "No API key is configured. Open Settings and enter the shared API key.");
  let res: Response;
  try {
    res = await fetch(buildUrl(path, query), { method: "GET", headers: { "X-API-Key": key } });
  } catch {
    throw new ApiError(0, "client.network", "Cannot reach the backend. Check the API base URL in Settings and that the server is running.");
  }
  if (!res.ok) {
    let d: any = null;
    try { d = (await res.json())?.detail; } catch { /* non-JSON body */ }
    throw new ApiError(res.status, d?.code ?? "error", d?.message ?? (res.statusText || `HTTP ${res.status}`), d?.issues ?? []);
  }
  const match = /filename="?([^";]+)"?/.exec(res.headers.get("Content-Disposition") ?? "");
  return { blob: await res.blob(), filename: match?.[1] ?? fallbackName };
}

/** Multipart upload (the browser sets the boundary, so no Content-Type here). The key stays in a header. */
export async function upload<T>(path: string, file: File): Promise<T> {
  const key = getApiKey();
  if (!key) throw new ApiError(0, "client.no_api_key", "No API key is configured. Open Settings and enter the shared API key.");
  const headers: Record<string, string> = { Accept: "application/json", "X-API-Key": key };
  const actor = getActor();
  if (actor) headers["X-Actor"] = actor;
  const form = new FormData();
  form.append("file", file);
  let res: Response;
  try {
    res = await fetch(buildUrl(path), { method: "POST", headers, body: form });
  } catch {
    throw new ApiError(0, "client.network", "Cannot reach the backend. Check the API base URL in Settings and that the server is running.");
  }
  let data: any = null;
  try { data = await res.json(); } catch { /* non-JSON body */ }
  if (!res.ok) {
    const d = data?.detail;
    if (d && typeof d === "object") throw new ApiError(res.status, d.code ?? "error", d.message ?? res.statusText, d.issues ?? [], d.current_revision);
    throw new ApiError(res.status, "error", typeof d === "string" ? d : res.statusText || `HTTP ${res.status}`);
  }
  return data as T;
}

export const api = {
  get: <T,>(path: string, query?: Query) => request<T>("GET", path, { query }),
  post: <T,>(path: string, body?: unknown) => request<T>("POST", path, { body }),
  put: <T,>(path: string, body?: unknown) => request<T>("PUT", path, { body }),
  patch: <T,>(path: string, body?: unknown) => request<T>("PATCH", path, { body }),
  delete: <T,>(path: string, query?: Query) => request<T>("DELETE", path, { query }),
  health: () => request<{ status: string }>("GET", "/health", { auth: false }),
};
