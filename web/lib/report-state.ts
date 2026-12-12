/** Weekly report states (DESIGN 21.5 and 21.6). Safe for client code. */
import { addDays } from "./format";
import type { StateIconName, Tone } from "./labels";
import type { WeekState } from "./schemas";

export const WEEK_STATE: Record<WeekState, { label: string; tone: Tone; icon: StateIconName }> = {
  partial: { label: "In progress", tone: "info", icon: "Clock" },
  open: { label: "Open for late data", tone: "attention", icon: "Clock" },
  complete: { label: "Complete", tone: "success", icon: "CheckCircle" },
};

/**
 * The list endpoint has no state, so it is derived: complete when the API says so; otherwise
 * "open" once the week (Monday to Sunday, UTC) is over, "partial" while it is running.
 */
export function deriveWeekState(
  weekStart: string,
  isComplete: boolean,
  now: Date = new Date(),
): WeekState {
  if (isComplete) return "complete";
  const today = now.toISOString().slice(0, 10);
  return today > addDays(weekStart, 6) ? "open" : "partial";
}

export const WEEK_PATTERN = /^\d{4}-\d{2}-\d{2}$/;

export function isValidDay(day: string): boolean {
  if (!WEEK_PATTERN.test(day)) return false;
  const date = new Date(`${day}T00:00:00Z`);
  return !Number.isNaN(date.getTime()) && date.toISOString().slice(0, 10) === day;
}

export function reportFileName(weekStart: string): string {
  return `support-copilot-week-${weekStart}.md`;
}
