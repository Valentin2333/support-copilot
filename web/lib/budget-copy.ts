import { utcClock } from "./demo-copy";
import { formatUsd, plural } from "./format";
import type { LLMBudget } from "./schemas";

/**
 * The daily LLM budget states (DESIGN 20.3, 21.4; D-49). Mock mode (`applies = false`) never
 * shows any budget UI, and an unknown state (`reached = null`) is never shown as reached.
 */

/** The stable text the API puts in `error` (DESIGN G-16), for APIs without `failure_reason`. */
export const BUDGET_ERROR_TEXT = "daily LLM budget reached";

/**
 * Whether a failed ticket failed because the daily budget was used up: `failure_reason ===
 * "llm_budget"` (DESIGN 20.3, D-51). Only when the field is absent (an older API) is the
 * documented substring of `error` the fallback; null never falls back.
 */
export function isBudgetFailure(ticket: {
  status: string;
  error: string | null;
  failure_reason?: string | null;
}): boolean {
  if (ticket.status !== "failed") return false;
  if (ticket.failure_reason !== undefined) return ticket.failure_reason === "llm_budget";
  return ticket.error?.includes(BUDGET_ERROR_TEXT) ?? false;
}

/** "00:00": when the budget resets, from `resets_at` (the API's next 00:00 UTC). */
export function budgetResetClock(budget: Pick<LLMBudget, "resets_at"> | null): string {
  return utcClock(budget?.resets_at) ?? "00:00";
}

/**
 * The reset time while the budget is reached and applies, else null. Past `resets_at` it is no
 * longer reached (the page may be older than the reset).
 */
export function budgetReachedUntil(budget: LLMBudget | null, now?: number): string | null {
  if (!budget?.applies || budget.reached !== true) return null;
  if (now !== undefined && Date.parse(budget.resets_at) <= now) return null;
  return budgetResetClock(budget);
}

/** The failed-ticket notice body when the budget stopped the agent (20.3). */
export function budgetFailureBody(budget: LLMBudget | null): string {
  return `The agent stopped before drafting because today’s LLM budget is used up. The budget resets at ${budgetResetClock(budget)} UTC; reprocess the ticket after that.`;
}

/**
 * The queue's compact notice (D-52): one short visible line, with a no-break space so
 * "{HH:MM} UTC" never splits if it wraps, and its screen-reader continuation.
 */
export function queueBudgetCopy(clock: string): { visible: string; hidden: string } {
  return {
    visible: `Daily AI budget used up until ${clock}\u00a0UTC.`,
    hidden: " New tickets fail until then; failed tickets can be reprocessed after that.",
  };
}

/** The test-email page's notice body. */
export function testEmailBudgetBody(clock: string): string {
  return `A test ticket created now fails without a draft. The budget resets at ${clock} UTC; you can reprocess it then.`;
}

/**
 * The Stats line (21.4): only when the budget applies and today's spend is known. `reached`
 * puts "Budget reached." in front, in the attention color.
 */
export function spendLine(budget: LLMBudget | null): { reached: boolean; text: string } | null {
  if (!budget?.applies || budget.spent_today_usd === null) return null;
  const unpriced = budget.unpriced_calls_today ?? 0;
  const text = [
    `Today’s LLM spend: ${formatUsd(budget.spent_today_usd)} of the ${formatUsd(budget.daily_budget_usd)} daily budget.`,
    `Resets at ${budgetResetClock(budget)} UTC.`,
    unpriced > 0
      ? `Includes ${plural(unpriced, "call")} without a known price, counted at $0.01 each.`
      : null,
  ]
    .filter(Boolean)
    .join(" ");
  return { reached: budget.reached === true, text };
}
