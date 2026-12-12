import "server-only";
import { headers } from "next/headers";
import { hitAll, RateLimiter, type RateLimitResult } from "@/lib/rate-limit";

/**
 * The dashboard server's rate limits (in-memory, single instance; see lib/rate-limit.ts).
 * The API has its own caps on top (the test form's hourly and daily spend caps).
 */
const MINUTE = 60_000;

// Kept on globalThis so dev-mode module reloads do not reset the counts.
const store = globalThis as typeof globalThis & {
  __copilotLimits?: ReturnType<typeof createLimiters>;
};

function createLimiters() {
  return {
    signInPerIp: new RateLimiter(5, MINUTE),
    signInGlobal: new RateLimiter(30, MINUTE),
    decisionPerSession: new RateLimiter(30, MINUTE),
    decisionPerIp: new RateLimiter(60, MINUTE),
    testEmailPerSession: new RateLimiter(5, MINUTE),
    testEmailPerIp: new RateLimiter(10, MINUTE),
    readsPerSession: new RateLimiter(240, MINUTE),
  };
}

function limiters() {
  store.__copilotLimits ??= createLimiters();
  return store.__copilotLimits;
}

/**
 * The client address. Next's own server appends the socket address to X-Forwarded-For, so
 * the last entry is the one a client cannot forge (unless a trusted proxy sits in front, in
 * which case it is that proxy's view of the client).
 */
export async function clientIp(): Promise<string> {
  const headerList = await headers();
  const forwarded = headerList.get("x-forwarded-for");
  const last = forwarded?.split(",").at(-1)?.trim();
  return last || headerList.get("x-real-ip") || "unknown";
}

export async function limitSignIn(): Promise<RateLimitResult> {
  const l = limiters();
  return hitAll([
    [l.signInGlobal, "all"],
    [l.signInPerIp, await clientIp()],
  ]);
}

export async function limitDecision(sessionId: string): Promise<RateLimitResult> {
  const l = limiters();
  return hitAll([
    [l.decisionPerIp, await clientIp()],
    [l.decisionPerSession, sessionId],
  ]);
}

export async function limitTestEmail(sessionId: string): Promise<RateLimitResult> {
  const l = limiters();
  return hitAll([
    [l.testEmailPerIp, await clientIp()],
    [l.testEmailPerSession, sessionId],
  ]);
}

export function limitReads(sessionId: string): RateLimitResult {
  return limiters().readsPerSession.hit(sessionId);
}
