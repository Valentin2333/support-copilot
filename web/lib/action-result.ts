import type { DecisionAction, ReplyStatus, TicketStatus } from "./schemas";

/** What a ticket Server Action returns to the browser: no stack traces, no API internals. */
export type ActionResult =
  | {
      ok: true;
      ticket: {
        id: string;
        status: TicketStatus;
        decision_action: DecisionAction | null;
        reply_status: ReplyStatus;
      };
    }
  | {
      ok: false;
      kind:
        | "signed_out"
        | "invalid_input"
        | "money_confirmation_required"
        | "rate_limited"
        | "unreachable"
        | "not_configured"
        | "unavailable"
        | "not_found"
        | "conflict"
        | "validation"
        | "invalid_response"
        | "unknown";
      detail?: string | null;
      retryAfterS?: number;
    };

export type ActionFailure = Extract<ActionResult, { ok: false }>;

/** Copy for a failed decision (DESIGN 20.3). */
export function decisionErrorCopy(failure: ActionFailure): string {
  switch (failure.kind) {
    case "conflict":
      return "This ticket was already decided by someone else. Reload to see their decision.";
    case "unavailable":
    case "unreachable":
    case "unknown":
    case "invalid_response":
      return "The decision could not be saved. Nothing was sent to the customer. Try again.";
    case "rate_limited":
      return `Too many changes in a short time. Wait ${failure.retryAfterS ?? 60} seconds, then try again. Nothing was sent.`;
    case "signed_out":
      return "Your session ended. Sign in again to continue. Nothing was sent.";
    case "money_confirmation_required":
      return "Confirm the money check in the dialog before approving. Nothing was sent.";
    case "not_configured":
      return "The dashboard is not allowed to call the API. Check DASHBOARD_API_TOKEN on both services.";
    case "not_found":
      return "This ticket could not be found, so your decision was not saved. Nothing was sent.";
    default:
      return "The decision could not be saved. Check the reply and try again. Nothing was sent.";
  }
}

/** Copy for a failed "Reprocess" (API: 409, 429 and 503 for test-form tickets, 503 on shutdown). */
export function reprocessErrorCopy(failure: ActionFailure): string {
  const detail = failure.detail ?? "";
  switch (failure.kind) {
    case "conflict":
      return `This ticket cannot be reprocessed${detail ? `: ${detail}` : ""}.`;
    case "rate_limited": {
      if (detail.includes("test form")) {
        const minutes = Math.max(1, Math.ceil((failure.retryAfterS ?? 3600) / 60));
        return `The test form has reached its limit for now, so the ticket was not reprocessed. Try again in about ${minutes} minutes.`;
      }
      return decisionErrorCopy(failure);
    }
    case "unavailable":
      if (detail.includes("turned off")) {
        return "The test form is turned off, so test tickets can't be reprocessed right now.";
      }
      if (detail.includes("shutting down")) return "The API is restarting. Try again in a moment.";
      return "Support Copilot can't reach its database right now. Try again in a moment.";
    case "signed_out":
      return "Your session ended. Sign in again to continue.";
    case "not_configured":
      return "The dashboard is not allowed to call the API. Check DASHBOARD_API_TOKEN on both services.";
    default:
      return "The ticket could not be sent back to the agent. Try again.";
  }
}
