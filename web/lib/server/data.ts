import "server-only";
import { cache } from "react";
import {
  type Category,
  dashboardConfig,
  stats,
  ticket,
  ticketCounts,
  ticketPage,
  weeklyReport,
  weeklyReportList,
} from "@/lib/schemas";
import { VIEW_META, type View } from "@/lib/views";
import { apiRequest } from "./api";

/**
 * Reads for Server Components and route handlers. The caller has already checked the
 * session (requireSession / the route handler); these only shape the API requests.
 */

export const PAGE_SIZE = 25;
/** Used until the API's /dashboard/config answers (DESIGN gap G-3). */
export const DEFAULT_AUTO_APPROVE_THRESHOLD = 0.85;

export function listTickets(params: {
  view: View;
  category: Category | null;
  q: string;
  cursor?: string | null;
  limit?: number;
}) {
  const meta = VIEW_META[params.view];
  const query = new URLSearchParams();
  for (const status of meta.statuses) query.append("status", status);
  if (params.category) query.set("category", params.category);
  if (params.q) query.set("q", params.q);
  if (params.cursor) query.set("cursor", params.cursor);
  query.set("order", meta.order);
  query.set("limit", String(params.limit ?? PAGE_SIZE));
  return apiRequest("/tickets", ticketPage, { query });
}

export function getTicket(id: string) {
  return apiRequest(`/tickets/${encodeURIComponent(id)}`, ticket);
}

export function getTicketCounts() {
  return apiRequest("/tickets/summary", ticketCounts, { timeoutMs: 5_000 });
}

/**
 * `GET /dashboard/config`, read once per request: the shell (demo banner), the page and the
 * not-found view all ask for it.
 */
export const getDashboardConfig = cache(() =>
  apiRequest("/dashboard/config", dashboardConfig, { timeoutMs: 5_000 }),
);

/** The config, or null when it cannot be read (callers then claim no demo or budget state). */
export async function readDashboardConfig() {
  const result = await getDashboardConfig();
  return result.ok ? result.data : null;
}

export function autoApproveThreshold(config: { auto_approve_threshold: number } | null): number {
  return config?.auto_approve_threshold ?? DEFAULT_AUTO_APPROVE_THRESHOLD;
}

export const STATS_WINDOWS = [7, 14, 30, 90] as const;
export type StatsWindow = (typeof STATS_WINDOWS)[number];

export function getStats(days: StatsWindow) {
  return apiRequest("/stats", stats, { query: new URLSearchParams({ days: String(days) }) });
}

export function listReports() {
  return apiRequest("/reports/weekly", weeklyReportList, {
    query: new URLSearchParams({ limit: "104" }),
  });
}

export function getReport(weekStart: string) {
  return apiRequest(`/reports/weekly/${encodeURIComponent(weekStart)}`, weeklyReport);
}
