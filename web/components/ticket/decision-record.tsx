"use client";

import { CaretDown } from "@phosphor-icons/react/ssr";
import Link from "next/link";
import { useEffect, useRef } from "react";
import { Badge } from "@/components/ui/badge";
import { buttonClasses } from "@/components/ui/button";
import { LocalTime } from "@/components/ui/local-time";
import { TICKET_STATUS, ticketStatusLabel } from "@/lib/labels";
import type { Ticket } from "@/lib/schemas";

/**
 * The decision record (DESIGN 16.5) that replaces the slip once a ticket is decided. After
 * a decision in this session, focus moves to "Next ticket needing approval" (DESIGN 20.4);
 * there is no auto-advance.
 */
export function DecisionRecord({
  ticket,
  nextHref,
  focusNext,
}: {
  ticket: Ticket;
  nextHref: string | null;
  focusNext: boolean;
}) {
  const nextRef = useRef<HTMLAnchorElement>(null);
  const meta = TICKET_STATUS[ticket.status];
  useEffect(() => {
    if (focusNext) nextRef.current?.focus();
  }, [focusNext]);

  // "Automatic" comes from the decision itself, never from the decided_by name.
  const auto = ticket.decision_action === "auto";
  return (
    <section
      aria-label="Decision"
      data-testid="decision-record"
      className="space-y-2 rounded-lg border border-line bg-surface p-4"
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-body text-fg-secondary">
        <Badge tone={meta.tone} icon={meta.icon}>
          {ticketStatusLabel(ticket.status, ticket.decision_action)}
        </Badge>
        {auto ? (
          <span>
            Auto-approved by the policy gate: every check passed and the reply was composed from
            verified facts.
          </span>
        ) : ticket.decided_by ? (
          <span>by {ticket.decided_by}</span>
        ) : null}
        {ticket.decided_at ? (
          <LocalTime iso={ticket.decided_at} className="text-small text-fg-tertiary" />
        ) : null}
      </div>
      {ticket.decision_note ? (
        <p className="plain-text text-body text-fg-secondary">Note: {ticket.decision_note}</p>
      ) : null}
      {nextHref ? (
        <Link ref={nextRef} href={nextHref} className={buttonClasses("secondary", "md", "mt-1")}>
          <CaretDown size={16} aria-hidden="true" />
          Next ticket needing approval
        </Link>
      ) : focusNext ? (
        <p className="text-small text-fg-tertiary">No other ticket in this queue needs approval.</p>
      ) : null}
    </section>
  );
}
