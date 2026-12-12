import { spendLine } from "@/lib/budget-copy";
import type { LLMBudget } from "@/lib/schemas";

/**
 * Today's LLM spend against the daily budget (DESIGN 21.4, D-49): one line, live, outside the
 * windowed strip. Only when the budget applies and today's spend is known.
 */
export function TodaySpend({ budget }: { budget: LLMBudget | null }) {
  const line = spendLine(budget);
  if (!line) return null;
  return (
    <p className="text-small text-fg-secondary" data-testid="today-spend">
      {line.reached ? (
        <span className="font-medium text-attention-fg">Budget reached. </span>
      ) : null}
      {line.text}
    </p>
  );
}
