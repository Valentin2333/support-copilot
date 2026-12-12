import { describe, expect, it } from "vitest";
import {
  addDays,
  formatAxisDay,
  formatDateTime,
  formatDuration,
  formatMoney,
  formatPercent,
  formatUsd,
  formatWeekRange,
  isMonday,
  mondayOf,
} from "@/lib/format";
import { deriveWeekState, isValidDay } from "@/lib/report-state";
import { DEFAULT_VIEW, filtersToQuery, parseFilters } from "@/lib/views";

describe("formatting", () => {
  it("formats money with its currency", () => {
    expect(formatMoney("84.00", "EUR")).toBe("€84.00");
    expect(formatMoney("12.5", "GBP")).toBe("£12.50");
  });

  it("formats LLM costs with sensible decimals", () => {
    expect(formatUsd(0)).toBe("$0.00");
    expect(formatUsd(0.0021)).toBe("$0.0021");
    expect(formatUsd(1.2)).toBe("$1.20");
  });

  it("formats rates and durations", () => {
    expect(formatPercent(0.4567)).toBe("46%");
    expect(formatPercent(0.034, true)).toBe("3.4%");
    expect(formatDuration(42)).toBe("42 s");
    expect(formatDuration(4320)).toBe("1 h 12 min");
    expect(formatDuration(3 * 86400 + 7200)).toBe("3 d 2 h");
  });

  it("formats dates in UTC on the server", () => {
    expect(formatDateTime("2026-12-12T13:05:00Z", "UTC")).toBe("12 Dec 2026, 13:05 UTC");
    expect(formatAxisDay("2026-12-08")).toBe("Tue 8");
    expect(formatWeekRange("2026-12-07")).toBe("7–13 Dec 2026");
    expect(formatWeekRange("2026-11-30")).toBe("30 Nov–6 Dec 2026");
    expect(formatWeekRange("2026-12-28")).toBe("28 Dec 2026–3 Jan 2027");
  });

  it("works with calendar days", () => {
    expect(addDays("2026-12-28", 7)).toBe("2027-01-04");
    expect(isMonday("2026-12-07")).toBe(true);
    expect(mondayOf("2026-12-12")).toBe("2026-12-07");
    expect(isValidDay("2026-02-30")).toBe(false);
    expect(isValidDay("2026-12-07")).toBe(true);
  });
});

describe("weekly report state", () => {
  const now = new Date("2026-12-12T10:00:00Z");
  it("derives the state the list endpoint does not send", () => {
    expect(deriveWeekState("2026-12-07", false, now)).toBe("partial");
    expect(deriveWeekState("2026-11-30", false, now)).toBe("open");
    expect(deriveWeekState("2026-11-30", true, now)).toBe("complete");
  });
});

describe("queue filters", () => {
  it("falls back to defaults for unknown values", () => {
    expect(parseFilters({ view: "nope", category: "weird", q: "  chipped  " })).toEqual({
      view: DEFAULT_VIEW,
      category: null,
      q: "chipped",
    });
  });

  it("round-trips through the query string", () => {
    const filters = parseFilters(new URLSearchParams("view=all&category=refund&q=mug"));
    expect(filtersToQuery(filters)).toBe("?view=all&category=refund&q=mug");
    expect(filtersToQuery(parseFilters({}))).toBe("");
  });

  it("caps the search length", () => {
    expect(parseFilters({ q: "x".repeat(500) }).q).toHaveLength(200);
  });
});
