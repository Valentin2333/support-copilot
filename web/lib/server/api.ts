import "server-only";
import type { z } from "zod";
import { apiErrorBody } from "@/lib/schemas";
import { apiBaseUrl, apiToken } from "./env";

/**
 * The only way the dashboard talks to the FastAPI API. Server-side only: it adds
 * `Authorization: Bearer DASHBOARD_API_TOKEN`, and `X-Copilot-Actor` (the signed-in
 * operator's display name, percent-encoded) for changes. Every response is validated with
 * zod; failures become an `ApiFailure` the screens turn into the copy in DESIGN.md 20.3.
 */

export type ApiFailureKind =
  | "unreachable" // network error or timeout
  | "not_configured" // no token here, or the API answers 401 / "not configured"
  | "unavailable" // 503: database down
  | "not_found"
  | "conflict"
  | "validation" // 422
  | "rate_limited" // 429
  | "invalid_response" // the body does not match the schema
  | "unknown";

export type ApiFailure = {
  kind: ApiFailureKind;
  status: number | null;
  /** The API's `detail` (only safe, fixed strings from our API), for logs and 409/422 copy. */
  detail: string | null;
  fieldErrors: { field: string; message: string }[];
  retryAfterS: number | null;
};

export type ApiResult<T> = { ok: true; data: T; status: number } | { ok: false; error: ApiFailure };

type RequestOptions = {
  method?: "GET" | "POST";
  json?: unknown;
  /** A pre-serialised body with its own headers (the signed webhook). */
  rawBody?: { body: string; headers: Record<string, string> };
  actor?: string;
  query?: URLSearchParams;
  timeoutMs?: number;
  /** Signed endpoints must not carry the dashboard token (each caller role has one credential). */
  withToken?: boolean;
};

const DEFAULT_TIMEOUT_MS = 10_000;

export async function apiRequest<S extends z.ZodType>(
  path: string,
  schema: S,
  options: RequestOptions = {},
): Promise<ApiResult<z.infer<S>>> {
  const { method = "GET", json, rawBody, actor, query, timeoutMs = DEFAULT_TIMEOUT_MS } = options;
  const withToken = options.withToken ?? true;
  const token = apiToken();
  if (withToken && !token) return failure("not_configured", null, "DASHBOARD_API_TOKEN is not set");

  const headers: Record<string, string> = { Accept: "application/json" };
  if (withToken && token) headers.Authorization = `Bearer ${token}`;
  if (actor) headers["X-Copilot-Actor"] = encodeURIComponent(actor);
  let body: string | undefined;
  if (rawBody) {
    body = rawBody.body;
    Object.assign(headers, rawBody.headers, { "Content-Type": "application/json" });
  } else if (json !== undefined) {
    body = JSON.stringify(json);
    headers["Content-Type"] = "application/json";
  }

  const url = `${apiBaseUrl()}${path}${query && query.size > 0 ? `?${query}` : ""}`;
  let response: Response;
  try {
    response = await fetch(url, {
      method,
      headers,
      body,
      cache: "no-store",
      redirect: "error",
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch {
    return failure("unreachable", null, null);
  }

  const payload = await readJson(response);
  if (!response.ok) return { ok: false, error: describeFailure(response, payload) };

  const parsed = schema.safeParse(payload);
  if (!parsed.success) {
    console.error(
      `API response for ${method} ${path} did not match the schema`,
      parsed.error.issues,
    );
    return failure("invalid_response", response.status, null);
  }
  return { ok: true, data: parsed.data, status: response.status };
}

async function readJson(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    return null;
  }
}

function failure(kind: ApiFailureKind, status: number | null, detail: string | null) {
  return {
    ok: false as const,
    error: { kind, status, detail, fieldErrors: [], retryAfterS: null },
  };
}

function describeFailure(response: Response, payload: unknown): ApiFailure {
  const parsed = apiErrorBody.safeParse(payload);
  const detail =
    parsed.success && typeof parsed.data.detail === "string" ? parsed.data.detail : null;
  const fieldErrors =
    parsed.success && Array.isArray(parsed.data.detail)
      ? parsed.data.detail.map((item) => ({
          field: String(item.loc?.at(-1) ?? ""),
          message: item.msg,
        }))
      : [];
  const status = response.status;
  const base = { status, detail, fieldErrors, retryAfterS: null };

  if (status === 401) return { ...base, kind: "not_configured" };
  if (status === 503) {
    const notConfigured = detail?.includes("not configured") ?? false;
    return { ...base, kind: notConfigured ? "not_configured" : "unavailable" };
  }
  if (status === 404) return { ...base, kind: "not_found" };
  if (status === 409) return { ...base, kind: "conflict" };
  if (status === 422) return { ...base, kind: "validation" };
  if (status === 429) {
    const retryAfter = Number.parseInt(response.headers.get("retry-after") ?? "", 10);
    return {
      ...base,
      kind: "rate_limited",
      retryAfterS: Number.isFinite(retryAfter) ? retryAfter : null,
    };
  }
  return { ...base, kind: "unknown" };
}

/** A failure from a read, in a form that can cross into Client Components. */
export type LoadError = { kind: ApiFailureKind };
