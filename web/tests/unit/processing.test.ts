import { describe, expect, it } from "vitest";
import { isTakingLong, TAKING_LONG_AFTER_MS } from "@/lib/processing";

describe("isTakingLong", () => {
  const created = Date.parse("2026-12-12T10:00:00Z");

  it("is false before two minutes", () => {
    expect(isTakingLong(created, created + TAKING_LONG_AFTER_MS - 1)).toBe(false);
  });

  it("is true from two minutes after created_at", () => {
    expect(isTakingLong(created, created + TAKING_LONG_AFTER_MS)).toBe(true);
    expect(isTakingLong(created, created + 36 * 60_000)).toBe(true);
  });

  it("is false for an unparseable timestamp", () => {
    expect(isTakingLong(Number.NaN, Date.now())).toBe(false);
  });
});
