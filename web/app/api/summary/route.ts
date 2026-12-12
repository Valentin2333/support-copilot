import { NextResponse } from "next/server";
import { getTicketCounts } from "@/lib/server/data";
import { NO_STORE, sessionOrResponse } from "@/lib/server/route-auth";

/** Counts for the navigation and the queue's delivery notice: `GET /tickets/summary`. */
export async function GET() {
  const auth = await sessionOrResponse();
  if (auth.response) return auth.response;
  const result = await getTicketCounts();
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
    },
    { headers: NO_STORE },
  );
}
