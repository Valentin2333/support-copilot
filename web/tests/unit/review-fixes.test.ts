import { describe, expect, it } from "vitest";
import { summarizeCategories } from "@/components/stats/stats-charts";
import { withFullStop } from "@/lib/format";
import { groupReasons } from "@/lib/labels";

describe("withFullStop", () => {
  it("adds a full stop only when missing", () => {
    expect(withFullStop("No draft was written.")).toBe("No draft was written.");
    expect(withFullStop("Model timed out")).toBe("Model timed out.");
    expect(withFullStop("Really? ")).toBe("Really?");
  });
});

describe("groupReasons", () => {
  it("orders reasons within a group by the DESIGN 16.3 table, most serious first", () => {
    const groups = groupReasons([
      "mixed_script",
      "credential_language",
      "prompt_injection_suspected",
    ]);
    expect(groups).toEqual([
      {
        group: "security",
        reasons: ["prompt_injection_suspected", "credential_language", "mixed_script"],
      },
    ]);
  });

  it("drops duplicates", () => {
    const [money] = groupReasons(["money_in_draft", "refund_request", "money_in_draft"]);
    expect(money?.reasons).toEqual(["refund_request", "money_in_draft"]);
  });
});

describe("summarizeCategories", () => {
  it("counts unclassified tickets the way the bars show them", () => {
    expect(
      summarizeCategories([
        { key: "refund", label: "Refund", value: 12 },
        { key: "unclassified", label: "Not classified", value: 99 },
      ]),
    ).toBe("Most common: Refund (12 tickets). 99 tickets not classified.");
  });

  it("handles a window with only classified tickets", () => {
    expect(summarizeCategories([{ key: "refund", label: "Refund", value: 1 }])).toBe(
      "Most common: Refund (1 ticket).",
    );
  });

  it("handles an empty window", () => {
    expect(summarizeCategories([])).toBe("No tickets in this window.");
  });
});
