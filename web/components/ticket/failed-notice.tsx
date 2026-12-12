"use client";

import { ArrowClockwise } from "@phosphor-icons/react/ssr";
import { useId } from "react";
import { Button } from "@/components/ui/button";
import { LocalTime } from "@/components/ui/local-time";
import { Notice } from "@/components/ui/notice";
import { budgetFailureBody, budgetReachedUntil, isBudgetFailure } from "@/lib/budget-copy";
import { withFullStop } from "@/lib/format";
import type { LLMBudget, Ticket } from "@/lib/schemas";

/**
 * A failed ticket (DESIGN 20.3). A budget failure is an attention notice, not danger: a limit
 * worked (D-49). While the budget is still reached, Reprocess is disabled with its reason,
 * because it would fail the same way.
 */
export function FailedNotice({
  ticket,
  budget,
  now,
  reprocessing,
  message,
  onReprocess,
}: {
  ticket: Ticket;
  budget: LLMBudget | null;
  now: number;
  reprocessing: boolean;
  message: string | null;
  onReprocess: () => void;
}) {
  const reasonId = useId();
  const canReprocess = ticket.source === "n8n" || ticket.source === "test_form";
  const budgetFailure = isBudgetFailure(ticket);
  const blockedUntil = budgetFailure ? budgetReachedUntil(budget, now) : null;
  return (
    <Notice
      tone={budgetFailure ? "attention" : "danger"}
      title={budgetFailure ? "Daily AI budget reached" : "Processing failed"}
      action={
        canReprocess ? (
          <>
            <Button
              size="sm"
              loading={reprocessing}
              disabled={blockedUntil !== null}
              aria-describedby={blockedUntil ? reasonId : undefined}
              icon={<ArrowClockwise size={16} aria-hidden="true" />}
              onClick={onReprocess}
            >
              Reprocess ticket
            </Button>
            {blockedUntil ? (
              <p id={reasonId} className="text-small text-fg-secondary">
                Available after {blockedUntil} UTC
              </p>
            ) : null}
          </>
        ) : null
      }
    >
      {budgetFailure ? (
        <p>{budgetFailureBody(budget)}</p>
      ) : (
        <p className="plain-text">
          {ticket.error ? withFullStop(ticket.error) : "The agent stopped before it finished."}
        </p>
      )}
      {canReprocess ? (
        budgetFailure ? null : (
          <p>Reprocessing runs the agent again on this email, with the API&rsquo;s model.</p>
        )
      ) : (
        <p>
          An operator can reprocess failed tickets with{" "}
          <code className="font-mono text-small">process_pending --include-failed</code>.
        </p>
      )}
      {ticket.reprocessed_by && ticket.reprocessed_at ? (
        <p className="text-small">
          Sent back to the agent by {ticket.reprocessed_by},{" "}
          <LocalTime iso={ticket.reprocessed_at} />.
        </p>
      ) : null}
      {message ? (
        <p role="alert" className="font-medium text-danger-fg">
          {message}
        </p>
      ) : null}
    </Notice>
  );
}
