"use client";

import { ArrowLeft, CaretDown, CaretUp, CircleNotch } from "@phosphor-icons/react/ssr";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useOptionalQueue } from "@/components/queue/queue-context";
import { setFocusIntent } from "@/components/shell/focus-intent";
import { PageTitle } from "@/components/shell/page-title";
import { Badge, RiskTag, Tag } from "@/components/ui/badge";
import { LocalTime } from "@/components/ui/local-time";
import { Notice } from "@/components/ui/notice";
import { Tooltip } from "@/components/ui/tooltip";
import {
  isMoneyRelated,
  isSecurityFlagged,
  SOURCE_LABEL,
  TEST_SOURCE_NOTICE,
  TICKET_STATUS,
  ticketStatusLabel,
} from "@/lib/labels";
import type { Ticket } from "@/lib/schemas";

/** Ticket header (DESIGN 21.3): back link, subject, meta line, status and risk, prev/next. */
export function TicketHeader({ ticket }: { ticket: Ticket }) {
  const queue = useOptionalQueue();
  const router = useRouter();
  const meta = TICKET_STATUS[ticket.status];
  const working = ticket.status === "processing" || ticket.status === "received";
  const neighbours = queue?.neighbours(ticket.id) ?? { previous: null, next: null };
  const inboxHref = `/inbox${queue?.query ?? ""}`;

  function go(id: string) {
    setFocusIntent("heading");
    router.push(queue ? queue.ticketHref(id) : `/tickets/${id}`);
  }

  return (
    <header className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <Link
          href={inboxHref}
          className="color-motion -ml-2 hidden h-control items-center gap-1.5 rounded-md px-2 text-body text-fg-accent hover:bg-surface-hover lg:inline-flex xl:hidden"
        >
          <ArrowLeft size={16} aria-hidden="true" />
          Inbox
        </Link>
        <div className="ml-auto hidden items-center gap-1 md:flex">
          <NavButton
            label="Previous ticket"
            shortcut="k"
            disabled={!neighbours.previous}
            onClick={() => neighbours.previous && go(neighbours.previous.id)}
          >
            <CaretUp size={16} aria-hidden="true" />
          </NavButton>
          <NavButton
            label="Next ticket"
            shortcut="j"
            disabled={!neighbours.next}
            onClick={() => neighbours.next && go(neighbours.next.id)}
          >
            <CaretDown size={16} aria-hidden="true" />
          </NavButton>
        </div>
      </div>
      <PageTitle id="ticket-subject" className="text-title wrap-anywhere">
        {ticket.subject ? ticket.subject : <span className="text-fg-tertiary">(no subject)</span>}
      </PageTitle>
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-small text-fg-secondary">
        <span className="wrap-anywhere">
          {ticket.customer_name ? `${ticket.customer_name} ` : ""}
          <span className="text-fg-tertiary">{ticket.customer_email}</span>
        </span>
        <LocalTime iso={ticket.received_at} />
        <Tag>{SOURCE_LABEL[ticket.source]}</Tag>
        {ticket.order_number ? <span className="font-mono">#{ticket.order_number}</span> : null}
      </p>
      <div className="flex flex-wrap items-center gap-2" data-testid="ticket-status">
        {working ? (
          <span className="inline-flex h-5 items-center gap-1 rounded-sm border border-info-line bg-info-bg px-1.5 font-medium text-caption text-info-fg">
            <CircleNotch size={14} aria-hidden="true" className="spin text-info-icon" />
            {meta.label}
          </span>
        ) : (
          <Badge tone={meta.tone} icon={meta.icon} title={meta.meaning}>
            {ticketStatusLabel(ticket.status, ticket.decision_action)}
          </Badge>
        )}
        {isSecurityFlagged(ticket) ? <RiskTag kind="security" /> : null}
        {isMoneyRelated(ticket) ? <RiskTag kind="money" /> : null}
      </div>
      {ticket.source !== "n8n" ? (
        <Notice tone="info" headingLevel={null}>
          {TEST_SOURCE_NOTICE[ticket.source]}
        </Notice>
      ) : null}
    </header>
  );
}

function NavButton({
  label,
  shortcut,
  disabled,
  onClick,
  children,
}: {
  label: string;
  shortcut: string;
  disabled: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <Tooltip content={label} shortcut={shortcut} side="bottom">
      <button
        type="button"
        aria-label={label}
        aria-keyshortcuts={shortcut}
        disabled={disabled}
        onClick={onClick}
        className="color-motion inline-flex size-control items-center justify-center rounded-md border border-line-control text-fg-secondary hover:bg-surface-hover disabled:border-line disabled:text-fg-disabled pointer-coarse:size-touch"
      >
        {children}
      </button>
    </Tooltip>
  );
}
