/** After this long from `created_at`, a ticket still being processed is "taking longer than usual" (DESIGN 20.1, D-34). */
export const TAKING_LONG_AFTER_MS = 2 * 60_000;

/**
 * True once a ticket that reached the API at `createdMs` has waited at least two minutes.
 * Uses `created_at` (the API's clock), never `received_at`, which the sender chooses.
 */
export function isTakingLong(createdMs: number, nowMs: number): boolean {
  if (Number.isNaN(createdMs)) return false;
  return nowMs - createdMs >= TAKING_LONG_AFTER_MS;
}
