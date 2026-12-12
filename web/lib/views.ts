/** Inbox views and the URL state of the queue (docs/DESIGN.md section 5). */
import { CATEGORIES, type Category, type TicketStatus } from "./schemas";

export const VIEWS = [
  "needs-approval",
  "all",
  "processing",
  "auto-approved",
  "approved",
  "rejected",
  "failed",
] as const;
export type View = (typeof VIEWS)[number];
export const DEFAULT_VIEW: View = "needs-approval";

export const VIEW_META: Record<
  View,
  { label: string; statuses: TicketStatus[]; order: "newest" | "oldest" }
> = {
  "needs-approval": { label: "Needs approval", statuses: ["awaiting_approval"], order: "oldest" },
  all: { label: "All", statuses: [], order: "newest" },
  processing: { label: "Processing", statuses: ["received", "processing"], order: "newest" },
  "auto-approved": { label: "Auto-approved", statuses: ["auto_approved"], order: "newest" },
  approved: { label: "Approved", statuses: ["approved"], order: "newest" },
  rejected: { label: "Rejected", statuses: ["rejected"], order: "newest" },
  failed: { label: "Failed", statuses: ["failed"], order: "newest" },
};

export const MAX_QUERY_CHARS = 200;

export type QueueFilters = { view: View; category: Category | null; q: string };

type ParamSource =
  | { get(name: string): string | null }
  | Record<string, string | string[] | undefined>;

function read(params: ParamSource, name: string): string | null {
  if (typeof (params as { get?: unknown }).get === "function") {
    return (params as { get(name: string): string | null }).get(name);
  }
  const value = (params as Record<string, string | string[] | undefined>)[name];
  return Array.isArray(value) ? (value[0] ?? null) : (value ?? null);
}

/** Reads the queue filters from URL search params; anything unknown falls back to defaults. */
export function parseFilters(params: ParamSource): QueueFilters {
  const view = read(params, "view");
  const category = read(params, "category");
  const q = (read(params, "q") ?? "").slice(0, MAX_QUERY_CHARS);
  return {
    view: (VIEWS as readonly string[]).includes(view ?? "") ? (view as View) : DEFAULT_VIEW,
    category: (CATEGORIES as readonly string[]).includes(category ?? "")
      ? (category as Category)
      : null,
    q: q.trim(),
  };
}

/** The query string for a set of filters, without defaults ("" when everything is default). */
export function filtersToQuery(filters: QueueFilters): string {
  const params = new URLSearchParams();
  if (filters.view !== DEFAULT_VIEW) params.set("view", filters.view);
  if (filters.category) params.set("category", filters.category);
  if (filters.q) params.set("q", filters.q);
  const query = params.toString();
  return query ? `?${query}` : "";
}

export function isDefaultFilters(filters: QueueFilters): boolean {
  return filters.view === DEFAULT_VIEW && !filters.category && !filters.q;
}
