"use client";

import Link from "next/link";
import type { KeyboardEvent, MouseEvent } from "react";
import { setFocusIntent } from "@/components/shell/focus-intent";
import { Badge, RiskTag } from "@/components/ui/badge";
import { cn } from "@/components/ui/cn";
import { LOW_BAND_BELOW, toPercent } from "@/lib/confidence";
import { formatAgo, formatDateTime, formatShortSpan } from "@/lib/format";
import {
  categoryLabel,
  isMoneyRelated,
  isSecurityFlagged,
  TICKET_STATUS,
  ticketStatusLabel,
} from "@/lib/labels";
import type { TicketSummary } from "@/lib/schemas";

/**
 * One queue row (DESIGN 14.8): a link, the whole row is the target. Its accessible name is
 * the visible text in order, risk tags included.
 */
export function QueueRow({
  ticket,
  href,
  selected,
  showStatus,
  waiting,
  now,
  index,
}: {
  ticket: TicketSummary;
  href: string;
  selected: boolean;
  showStatus: boolean;
  waiting: boolean;
  now: number;
  index: number;
}) {
  const status = TICKET_STATUS[ticket.status];
  const who = ticket.customer_name || ticket.customer_email;
  const seconds = (now - new Date(ticket.received_at).getTime()) / 1000;
  const time = waiting ? `Waiting ${formatShortSpan(seconds)}` : formatAgo(ticket.received_at, now);
  const low = ticket.confidence !== null && ticket.confidence < LOW_BAND_BELOW;

  return (
    <li>
      <Link
        href={href}
        data-queue-row={index}
        data-ticket-id={ticket.id}
        aria-current={selected ? "page" : undefined}
        onClick={(event: MouseEvent) => {
          // detail === 0: activated from the keyboard (Enter).
          setFocusIntent(event.detail === 0 ? "heading" : "keep");
        }}
        onKeyDown={(event: KeyboardEvent) => {
          if (event.key === "Enter") setFocusIntent("heading");
        }}
        className={cn(
          "color-motion relative block border-line border-b border-l-2 px-4 py-3 focus-visible:-outline-offset-2",
          selected
            ? "border-l-accent bg-surface-selected"
            : "border-l-transparent hover:bg-surface-hover",
        )}
      >
        <span className="flex items-baseline justify-between gap-3">
          <span className="min-w-0 truncate font-medium text-body text-fg" title={who}>
            {who}
          </span>
          <time
            dateTime={ticket.received_at}
            title={formatDateTime(ticket.received_at)}
            className="tabular shrink-0 text-caption text-fg-tertiary"
          >
            {time}
          </time>
        </span>
        <span className="mt-0.5 block truncate text-small text-fg-secondary" title={ticket.subject}>
          {ticket.subject || "(no subject)"}
        </span>
        {/* Line 3 stays one line (DESIGN 14.8, D-46): badges, order number and confidence never
            shrink; the category takes what is left, truncates first and hides rather than
            showing a few letters. Badges wrap, whole, when they do not fit with the order
            number and confidence, which then stay on the first badge line (D-47): every item
            is one badge high and the line aligns to the top. */}
        <span data-testid="row-meta" className="mt-2 flex items-start gap-2">
          <span className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 empty:hidden">
            {showStatus ? (
              <Badge tone={status.tone} icon={status.icon}>
                {ticketStatusLabel(ticket.status, ticket.decision_action)}
              </Badge>
            ) : null}
            {isSecurityFlagged(ticket) ? <RiskTag kind="security" /> : null}
            {isMoneyRelated(ticket) ? <RiskTag kind="money" /> : null}
            {ticket.reply_status === "failed" ? (
              <Badge tone="danger" icon="WarningCircle">
                Send failed
              </Badge>
            ) : null}
          </span>
          {ticket.order_number ? (
            <span
              data-testid="row-order"
              className="flex h-5 shrink-0 items-center font-mono text-caption text-fg-tertiary"
            >
              #{ticket.order_number}
            </span>
          ) : null}
          {ticket.confidence !== null ? (
            <span
              data-testid="row-confidence"
              className="tabular flex h-5 shrink-0 items-center whitespace-pre text-caption text-fg-tertiary"
            >
              {toPercent(ticket.confidence)}%
              {low ? <span className="text-attention-fg"> Low</span> : null}
            </span>
          ) : null}
          {ticket.category ? (
            <span
              className="category-fit flex h-5 min-w-0 flex-1 items-center"
              data-testid="row-category"
            >
              <span
                aria-hidden="true"
                title={categoryLabel(ticket.category)}
                className="hidden min-w-0 truncate text-caption text-fg-tertiary category-fits:block"
              >
                {categoryLabel(ticket.category)}
              </span>
              <span className="sr-only">{categoryLabel(ticket.category)}</span>
            </span>
          ) : null}
        </span>
      </Link>
    </li>
  );
}
