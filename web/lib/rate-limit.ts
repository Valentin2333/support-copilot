/**
 * In-memory sliding-window rate limiter for the dashboard's server.
 *
 * Single instance only: the counts live in this process, so several replicas would each
 * allow the full budget, and a restart resets them. That is enough for one dashboard
 * container in front of one API; a shared store (Redis, Postgres) would be needed beyond it.
 */

export type RateLimitResult = { ok: true } | { ok: false; retryAfterS: number };

export class RateLimiter {
  private readonly hits = new Map<string, number[]>();
  private lastSweep = 0;

  constructor(
    readonly limit: number,
    readonly windowMs: number,
    private readonly maxKeys = 10_000,
  ) {}

  /** Records one attempt for `key` and says whether it is within the limit. */
  hit(key: string, nowMs: number = Date.now()): RateLimitResult {
    this.sweep(nowMs);
    const recent = this.recent(key, nowMs);
    if (recent.length >= this.limit) {
      const oldest = recent[0] ?? nowMs;
      return {
        ok: false,
        retryAfterS: Math.max(1, Math.ceil((oldest + this.windowMs - nowMs) / 1000)),
      };
    }
    recent.push(nowMs);
    this.hits.set(key, recent);
    return { ok: true };
  }

  /** Whether `key` would be refused right now, without recording anything. */
  check(key: string, nowMs: number = Date.now()): RateLimitResult {
    const recent = this.recent(key, nowMs);
    if (recent.length < this.limit) return { ok: true };
    const oldest = recent[0] ?? nowMs;
    return {
      ok: false,
      retryAfterS: Math.max(1, Math.ceil((oldest + this.windowMs - nowMs) / 1000)),
    };
  }

  reset(key: string): void {
    this.hits.delete(key);
  }

  get size(): number {
    return this.hits.size;
  }

  private recent(key: string, nowMs: number): number[] {
    const since = nowMs - this.windowMs;
    return (this.hits.get(key) ?? []).filter((time) => time > since);
  }

  /** Drops expired keys now and then, and caps memory if a flood of keys arrives. */
  private sweep(nowMs: number): void {
    if (nowMs - this.lastSweep < this.windowMs && this.hits.size < this.maxKeys) return;
    this.lastSweep = nowMs;
    const since = nowMs - this.windowMs;
    for (const [key, times] of this.hits) {
      if (!times.some((time) => time > since)) this.hits.delete(key);
    }
    // Still too many live keys: forget the oldest ones (Map keeps insertion order).
    for (const key of this.hits.keys()) {
      if (this.hits.size < this.maxKeys) break;
      this.hits.delete(key);
    }
  }
}

/** Applies several limiters; the first refusal wins, and nothing is recorded past it. */
export function hitAll(checks: ReadonlyArray<[RateLimiter, string]>, nowMs = Date.now()) {
  for (const [limiter, key] of checks) {
    const verdict = limiter.check(key, nowMs);
    if (!verdict.ok) return verdict;
  }
  for (const [limiter, key] of checks) limiter.hit(key, nowMs);
  return { ok: true } as const;
}
