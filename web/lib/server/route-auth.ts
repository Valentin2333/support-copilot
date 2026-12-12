import "server-only";
import { NextResponse } from "next/server";
import type { Session } from "@/lib/session-token";
import { limitReads } from "./limits";
import { getSession } from "./session";

/** For route handlers: the session, or the response to send instead (401 / 429). */
export async function sessionOrResponse(): Promise<
  { session: Session; response?: never } | { session?: never; response: NextResponse }
> {
  const session = await getSession();
  if (!session) {
    return { response: NextResponse.json({ error: "signed_out" }, { status: 401 }) };
  }
  const limit = limitReads(session.sid);
  if (!limit.ok) {
    return {
      response: NextResponse.json(
        { error: "rate_limited" },
        { status: 429, headers: { "Retry-After": String(limit.retryAfterS) } },
      ),
    };
  }
  return { session };
}

export const NO_STORE = { "Cache-Control": "no-store" };
