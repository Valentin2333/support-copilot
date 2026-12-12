import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import type { z } from "zod";
import {
  dashboardConfig,
  orderSnapshot,
  stats,
  ticket,
  ticketCounts,
  ticketPage,
  weeklyReport,
  weeklyReportList,
} from "@/lib/schemas";

// Responses captured from the running API (LLM_MOCK=true, seed_demo --extra 60) on
// 2026-12-12. If the API changes shape, these files are captured again and this fails
// first, instead of a screen at runtime.
function fixture(name: string): unknown {
  const path = fileURLToPath(new URL(`../fixtures/${name}`, import.meta.url));
  return JSON.parse(readFileSync(path, "utf-8"));
}

function expectValid(schema: z.ZodType, name: string) {
  const result = schema.safeParse(fixture(name));
  if (!result.success)
    throw new Error(`${name}: ${JSON.stringify(result.error.issues.slice(0, 3), null, 2)}`);
  return result.data;
}

describe("zod schemas against real API responses", () => {
  it("GET /tickets", () => {
    const page = expectValid(ticketPage, "tickets-page.json") as z.infer<typeof ticketPage>;
    expect(page.items.length).toBeGreaterThan(0);
    expect(page.items.every((item) => "reply_status" in item)).toBe(true);
    expectValid(ticketPage, "tickets-awaiting.json");
  });

  it.each(["awaiting_approval", "auto_approved", "rejected", "approved", "failed"])(
    "GET /tickets/{id} (%s)",
    (status) => {
      const parsed = expectValid(ticket, `ticket-${status}.json`) as z.infer<typeof ticket>;
      expect(parsed.status).toBe(status);
      if (parsed.order_snapshot)
        expect(orderSnapshot.safeParse(parsed.order_snapshot).success).toBe(true);
    },
  );

  it("an automatic decision is marked by decision_action", () => {
    const parsed = ticket.parse(fixture("ticket-auto_approved.json"));
    expect(parsed.decision_action).toBe("auto");
  });

  it("GET /tickets/summary", () => {
    const counts = expectValid(ticketCounts, "tickets-summary.json") as z.infer<
      typeof ticketCounts
    >;
    expect(counts.by_status).toHaveProperty("awaiting_approval");
  });

  it("GET /dashboard/config", () => {
    expectValid(dashboardConfig, "dashboard-config.json");
  });

  it("GET /stats", () => {
    const parsed = expectValid(stats, "stats-30.json") as z.infer<typeof stats>;
    expect(parsed.window.days).toBe(30);
    expect(parsed.daily.length).toBeGreaterThan(0);
  });

  it("GET /reports/weekly and /reports/weekly/{week}", () => {
    expectValid(weeklyReportList, "reports-list.json");
    const report = expectValid(weeklyReport, "report-2026-11-30.json") as z.infer<
      typeof weeklyReport
    >;
    expect(report.metrics?.week.start).toBe("2026-11-30");
  });

  it("rejects a response that lost a required field", () => {
    const broken = { ...(fixture("ticket-approved.json") as Record<string, unknown>) };
    delete broken.status;
    expect(ticket.safeParse(broken).success).toBe(false);
  });
});
