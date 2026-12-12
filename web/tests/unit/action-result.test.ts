import { describe, expect, it } from "vitest";
import { decisionErrorCopy, reprocessErrorCopy } from "@/lib/action-result";

describe("error copy for ticket actions", () => {
  it("a failed decision always says nothing was sent", () => {
    for (const kind of [
      "unavailable",
      "unreachable",
      "unknown",
      "rate_limited",
      "signed_out",
    ] as const) {
      expect(decisionErrorCopy({ ok: false, kind })).toMatch(/Nothing was sent|could not be saved/);
    }
    expect(decisionErrorCopy({ ok: false, kind: "conflict" })).toContain("already decided");
  });

  it("reprocess: the test form's cap, rounded up to minutes", () => {
    const copy = reprocessErrorCopy({
      ok: false,
      kind: "rate_limited",
      detail: "the test form's limit is reached; try again later",
      retryAfterS: 125,
    });
    expect(copy).toContain("Try again in about 3 minutes");
  });

  it("reprocess: turned off and shutting down are told apart", () => {
    expect(
      reprocessErrorCopy({ ok: false, kind: "unavailable", detail: "the test form is turned off" }),
    ).toContain("turned off");
    expect(
      reprocessErrorCopy({
        ok: false,
        kind: "unavailable",
        detail: "the API is shutting down; try again",
      }),
    ).toBe("The API is restarting. Try again in a moment.");
    expect(
      reprocessErrorCopy({ ok: false, kind: "conflict", detail: "ticket is not failed" }),
    ).toBe("This ticket cannot be reprocessed: ticket is not failed.");
  });
});
