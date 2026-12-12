import { describe, expect, it } from "vitest";
import { citationPath } from "@/lib/citation-path";

// D-52: doc_title plus the heading segments after it, joined with " › "; never ">".
describe("citation source path", () => {
  it("drops a first segment that repeats the title", () => {
    expect(citationPath("Refund policy", "Refund policy > Damaged items > Partial refunds")).toBe(
      "Refund policy › Damaged items › Partial refunds",
    );
  });

  it("keeps a first segment that is not the title", () => {
    expect(citationPath("Refund policy", "Damaged items > Partial refunds")).toBe(
      "Refund policy › Damaged items › Partial refunds",
    );
  });

  it("the title alone when nothing remains", () => {
    expect(citationPath("Refund policy", "Refund policy")).toBe("Refund policy");
    expect(citationPath("Refund policy", "")).toBe("Refund policy");
  });

  it("never shows '>'", () => {
    expect(citationPath("Shipping", "Shipping >  > Delays>Storms")).toBe(
      "Shipping › Delays › Storms",
    );
  });
});
