import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { TodaySpend } from "@/components/stats/today-spend";
import { FailedNotice } from "@/components/ticket/failed-notice";
import {
  budgetFailureBody,
  budgetReachedUntil,
  isBudgetFailure,
  queueBudgetCopy,
  spendLine,
  testEmailBudgetBody,
} from "@/lib/budget-copy";
import { type LLMBudget, ticket as ticketSchema } from "@/lib/schemas";
import failedFixture from "../fixtures/ticket-failed.json";

// D-49: the daily LLM budget's states. Mock mode (applies = false) and an unknown state
// (reached = null) never show budget UI.
const NOW = Date.parse("2026-12-12T15:00:00Z");
const budget = (over: Partial<LLMBudget> = {}): LLMBudget => ({
  daily_budget_usd: 1,
  applies: true,
  spent_today_usd: 0.42,
  unpriced_calls_today: 0,
  reached: false,
  resets_at: "2026-12-13T00:00:00Z",
  ...over,
});
const reached = budget({ spent_today_usd: 1.02, reached: true });
const BUDGET_ERROR = "classify failed: daily LLM budget reached (resets at 00:00 UTC)";

describe("which failures are budget failures (G-16)", () => {
  const failed = { status: "failed", error: "classify failed: timeout" };

  it("the structured failure_reason decides when the API sends one", () => {
    expect(isBudgetFailure({ ...failed, failure_reason: "llm_budget" })).toBe(true);
    expect(isBudgetFailure({ ...failed, error: BUDGET_ERROR, failure_reason: "other" })).toBe(
      false,
    );
  });

  it("only when the field is missing (an older API) is the error text the fallback", () => {
    expect(isBudgetFailure({ status: "failed", error: BUDGET_ERROR })).toBe(true);
    expect(isBudgetFailure(failed)).toBe(false);
    expect(isBudgetFailure({ status: "failed", error: null })).toBe(false);
  });

  it("a null failure_reason never falls back to the error text (D-51)", () => {
    expect(isBudgetFailure({ status: "failed", error: BUDGET_ERROR, failure_reason: null })).toBe(
      false,
    );
  });

  it("only failed tickets", () => {
    expect(isBudgetFailure({ status: "approved", error: null, failure_reason: "llm_budget" })).toBe(
      false,
    );
  });
});

describe("budget reached (20.3)", () => {
  it("only when it applies and is reached, until it resets", () => {
    expect(budgetReachedUntil(reached, NOW)).toBe("00:00");
    expect(budgetReachedUntil(budget(), NOW)).toBeNull();
    expect(budgetReachedUntil(budget({ reached: null }), NOW)).toBeNull();
    expect(budgetReachedUntil({ ...reached, applies: false }, NOW)).toBeNull();
    expect(budgetReachedUntil(null, NOW)).toBeNull();
    expect(budgetReachedUntil(reached, Date.parse("2026-12-13T00:00:01Z"))).toBeNull();
  });

  it("queue and test-email copy", () => {
    expect(queueBudgetCopy("00:00")).toEqual({
      visible: "Daily AI budget used up until 00:00\u00a0UTC.",
      hidden: " New tickets fail until then; failed tickets can be reprocessed after that.",
    });
    expect(testEmailBudgetBody("00:00")).toBe(
      "A test ticket created now fails without a draft. The budget resets at 00:00 UTC; you can reprocess it then.",
    );
  });

  it("the failed-ticket body uses resets_at, else 00:00", () => {
    expect(budgetFailureBody(budget({ resets_at: "2026-12-13T01:00:00Z" }))).toContain(
      "The budget resets at 01:00 UTC; reprocess the ticket after that.",
    );
    expect(budgetFailureBody(null)).toContain("resets at 00:00 UTC");
  });
});

describe("the failed-ticket notice", () => {
  const base = ticketSchema.parse(failedFixture);
  const budgetTicket = {
    ...base,
    source: "n8n" as const,
    error: BUDGET_ERROR,
    failure_reason: "llm_budget",
  };
  const render = (ticket: typeof base, b: LLMBudget | null) =>
    renderToStaticMarkup(
      <FailedNotice
        ticket={ticket}
        budget={b}
        now={NOW}
        reprocessing={false}
        message={null}
        onReprocess={() => {}}
      />,
    );

  it("a budget failure is attention, without the raw error, Reprocess disabled while reached", () => {
    const html = render(budgetTicket, reached);
    expect(html).toContain("Daily AI budget reached");
    expect(html).toContain("today’s LLM budget is used up");
    expect(html).not.toContain(BUDGET_ERROR);
    expect(html).not.toContain("Processing failed");
    expect(html).toContain("Available after 00:00 UTC");
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>[\s\S]*Reprocess ticket/);
  });

  it("once the budget is no longer reached, Reprocess is enabled again", () => {
    const html = render(budgetTicket, budget());
    expect(html).toContain("Reprocess ticket");
    expect(html).not.toContain("Available after");
    expect(html).not.toMatch(/disabled=""/);
  });

  it("an unknown budget state does not block Reprocess", () => {
    expect(render(budgetTicket, budget({ reached: null }))).not.toContain("Available after");
  });

  it("failure_reason null: the danger notice, even with the budget text in the error", () => {
    const html = render({ ...budgetTicket, failure_reason: null }, reached);
    expect(html).toContain("Processing failed");
    expect(html).not.toContain("Daily AI budget reached");
    expect(html).not.toContain("Available after");
  });

  it("other failures keep the danger notice with the error", () => {
    const html = render({ ...base, source: "n8n", error: "classify failed: timeout" }, reached);
    expect(html).toContain("Processing failed");
    expect(html).toContain("classify failed: timeout.");
    expect(html).not.toContain("Available after");
  });

  it("demo tickets have no button: the operator command instead", () => {
    const html = render({ ...budgetTicket, source: "demo" }, reached);
    expect(html).toContain("Daily AI budget reached");
    expect(html).toContain("process_pending --include-failed");
    expect(html).not.toContain("Reprocess ticket");
  });
});

describe("today's spend on Stats (21.4)", () => {
  it("spend of the budget and the reset", () => {
    expect(spendLine(budget())).toEqual({
      reached: false,
      text: "Today’s LLM spend: $0.42 of the $1.00 daily budget. Resets at 00:00 UTC.",
    });
  });

  it("calls without a known price", () => {
    expect(spendLine(budget({ unpriced_calls_today: 3 }))?.text).toContain(
      " Includes 3 calls without a known price, counted at $0.01 each.",
    );
    expect(spendLine(budget({ unpriced_calls_today: 1 }))?.text).toContain("Includes 1 call ");
  });

  it("reached: the line starts with Budget reached., in the attention color", () => {
    const html = renderToStaticMarkup(<TodaySpend budget={reached} />);
    expect(html).toMatch(
      /^<p[^>]*><span class="[^"]*text-attention-fg[^"]*">Budget reached\. <\/span>Today’s LLM spend: \$1\.02 of the \$1\.00/,
    );
  });

  it("nothing in mock mode, with unknown spend, or without a config", () => {
    expect(spendLine(budget({ applies: false }))).toBeNull();
    expect(spendLine(budget({ spent_today_usd: null }))).toBeNull();
    expect(spendLine(null)).toBeNull();
    expect(renderToStaticMarkup(<TodaySpend budget={null} />)).toBe("");
  });
});
