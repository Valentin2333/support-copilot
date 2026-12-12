import { describe, expect, it } from "vitest";
import { hitAll, RateLimiter } from "@/lib/rate-limit";

describe("RateLimiter", () => {
  it("allows the limit, then refuses with Retry-After", () => {
    const limiter = new RateLimiter(3, 60_000);
    expect(limiter.hit("a", 0)).toEqual({ ok: true });
    expect(limiter.hit("a", 1_000)).toEqual({ ok: true });
    expect(limiter.hit("a", 2_000)).toEqual({ ok: true });
    expect(limiter.hit("a", 3_000)).toEqual({ ok: false, retryAfterS: 57 });
    expect(limiter.hit("b", 3_000)).toEqual({ ok: true });
  });

  it("slides: old hits stop counting", () => {
    const limiter = new RateLimiter(1, 10_000);
    expect(limiter.hit("a", 0).ok).toBe(true);
    expect(limiter.hit("a", 9_999).ok).toBe(false);
    expect(limiter.hit("a", 10_001).ok).toBe(true);
  });

  it("check does not record", () => {
    const limiter = new RateLimiter(1, 10_000);
    expect(limiter.check("a", 0).ok).toBe(true);
    expect(limiter.hit("a", 0).ok).toBe(true);
    expect(limiter.check("a", 1).ok).toBe(false);
    limiter.reset("a");
    expect(limiter.check("a", 1).ok).toBe(true);
  });

  it("hitAll records nothing when any limit refuses", () => {
    const perIp = new RateLimiter(10, 60_000);
    const perSession = new RateLimiter(1, 60_000);
    expect(
      hitAll(
        [
          [perIp, "ip"],
          [perSession, "s"],
        ],
        0,
      ).ok,
    ).toBe(true);
    expect(
      hitAll(
        [
          [perIp, "ip"],
          [perSession, "s"],
        ],
        1,
      ).ok,
    ).toBe(false);
    // The refused attempt did not use up the IP's budget.
    for (let i = 0; i < 9; i++) expect(perIp.hit("ip", 2).ok).toBe(true);
    expect(perIp.hit("ip", 2).ok).toBe(false);
  });
});
