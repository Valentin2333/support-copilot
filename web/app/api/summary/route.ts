import { NextResponse } from "next/server";
import { budgetReachedUntil } from "@/lib/budget-copy";
import { getTicketCounts, readDashboardConfig } from "@/lib/server/data";
import { NO_STORE, sessionOrResponse } from "@/lib/server/route-auth";

/**
 * Counts for the navigation and the queue's notices: `GET /tickets/summary`, plus when the
 * daily LLM budget resets if it is reached now (`GET /dashboard/config`, D-49; null when it is
 * not reached, does not apply or is unknown).
 */
export async function GET() {
  const auth = await sessionOrResponse();
  if (auth.response) return auth.response;
  const [result, config] = await Promise.all([getTicketCounts(), readDashboardConfig()]);
  if (!result.ok) {
    return NextResponse.json({ error: result.error.kind }, { status: 502, headers: NO_STORE });
  }
  const counts = result.data;
  return NextResponse.json(
    {
      needs_approval: counts.by_status.awaiting_approval ?? 0,
      replies_failed: counts.replies_failed,
      replies_stuck: counts.replies_stuck,
      total: counts.total,
      budget_reached_until: budgetReachedUntil(config?.llm_budget ?? null, Date.now()),
    },
    { headers: NO_STORE },
  );
}
