import "server-only";
import { headers } from "next/headers";
import { clientAddress } from "@/lib/client-address";
import { hitAll, RateLimiter, type RateLimitResult } from "@/lib/rate-limit";
import { trustedProxyHops } from "./env";

/**
 * The dashboard server's rate limits (in-memory, single instance; see lib/rate-limit.ts).
 * The API has its own caps on top (the test form's hourly and daily spend caps).
 * Per-client limits key on the address a trusted proxy reports (TRUSTED_PROXY_HOPS); without
 * one, all clients share a key, so those limits act as overall caps and cannot be bypassed
 * by sending a made-up X-Forwarded-For.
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

/** The one bucket every client shares when no trusted proxy tells us who they are. */
const SHARED_CLIENT = "shared";

/** The trusted client address, or null (see lib/client-address.ts and TRUSTED_PROXY_HOPS). */
export async function clientIp(): Promise<string | null> {
  const headerList = await headers();
  return clientAddress(headerList.get("x-forwarded-for"), trustedProxyHops());
}

/** Key for per-client limits: the trusted address, or one shared key for everybody. */
async function clientKey(): Promise<string> {
  return (await clientIp()) ?? SHARED_CLIENT;
}

export type SignInGate = {
  /** Whether another attempt may be checked now. Records nothing. */
  check: () => RateLimitResult;
  /** Counts one wrong password against the budgets. */
  recordFailure: () => void;
};

/**
 * Sign-in budgets count failed passwords only (30 a minute in total, 5 per trusted client
 * address). The client is resolved once, up front, so the caller can check, compare the
 * password and record a failure without an await in between: parallel guesses cannot all
 * pass the check before any of them is counted.
 *
 * Without a trusted proxy every client shares one key, so the per-client limit is skipped
 * and the global one applies. Trade-off: anyone can use up that budget with wrong passwords
 * and lock everybody out of signing in for up to a minute (existing sessions keep working).
 * A correct password is not let through while locked, because checking it then would give
 * an attacker unlimited guesses.
 */
export async function signInGate(): Promise<SignInGate> {
  const l = limiters();
  const ip = await clientIp();
  const checks: Array<[RateLimiter, string]> = [[l.signInGlobal, "all"]];
  if (ip) checks.push([l.signInPerIp, ip]);
  return {
    check: () => {
      for (const [limiter, key] of checks) {
        const verdict = limiter.check(key);
        if (!verdict.ok) return verdict;
      }
      return { ok: true };
    },
    recordFailure: () => {
      for (const [limiter, key] of checks) limiter.hit(key);
    },
  };
}

export async function limitDecision(sessionId: string): Promise<RateLimitResult> {
  const l = limiters();
  return hitAll([
    [l.decisionPerIp, await clientKey()],
    [l.decisionPerSession, sessionId],
  ]);
}

export async function limitTestEmail(sessionId: string): Promise<RateLimitResult> {
  const l = limiters();
  return hitAll([
    [l.testEmailPerIp, await clientKey()],
    [l.testEmailPerSession, sessionId],
  ]);
}

export function limitReads(sessionId: string): RateLimitResult {
  return limiters().readsPerSession.hit(sessionId);
}
