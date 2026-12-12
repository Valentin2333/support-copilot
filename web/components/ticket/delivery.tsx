import { ArrowClockwise } from "@phosphor-icons/react/ssr";
import type { ReactNode } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { LocalTime } from "@/components/ui/local-time";
import { Notice } from "@/components/ui/notice";
import { formatShortSpan } from "@/lib/format";
import { isTestSource, REPLY_STATUS } from "@/lib/labels";
import type { ReplyStatus, TicketSource, TicketStatus } from "@/lib/schemas";
import { Section } from "./section";

/** A reply stuck in "sending" may be retried this long after it was claimed (the API's rule). */
export const STUCK_AFTER_MS = 15 * 60_000;

export type DeliveryFacts = {
  source: TicketSource;
  status: TicketStatus;
  reply_status: ReplyStatus;
  reply_claimed_at: string | null;
  reply_sent_at: string | null;
  reply_error: string | null;
  reply_retried_by?: string | null;
  reply_retried_at?: string | null;
};

export function isStuck(facts: DeliveryFacts, now: number): boolean {
  if (facts.reply_status !== "sending" || !facts.reply_claimed_at) return false;
  return now - new Date(facts.reply_claimed_at).getTime() >= STUCK_AFTER_MS;
}

/**
 * Reply delivery (DESIGN 16.2 and 21.3 section 6). Pure: no hooks, so every state can be
 * rendered in unit tests. A failed reply retries without a dialog (nothing reached the
 * customer); a stuck one asks first (`onRetry(true)`), because it may already have been sent.
 */
export function DeliverySection({
  facts,
  now,
  onRetry,
  retrying,
  error,
}: {
  facts: DeliveryFacts;
  now: number;
  onRetry: (stuck: boolean) => void;
  retrying: boolean;
  error?: ReactNode;
}) {
  const meta = REPLY_STATUS[facts.reply_status];
  const stuck = isStuck(facts, now);
  return (
    <Section title="Reply delivery" testId="delivery">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={stuck ? "attention" : meta.tone} icon={stuck ? "Warning" : meta.icon}>
          {meta.label}
        </Badge>
        <p className="text-body text-fg-secondary">{describe(facts, now, stuck)}</p>
      </div>
      {facts.reply_status === "failed" ? (
        <div className="space-y-3">
          {facts.reply_error ? (
            <p className="plain-text text-body text-danger-fg">{facts.reply_error}</p>
          ) : null}
          <Button
            variant="primary"
            icon={<ArrowClockwise size={16} aria-hidden="true" />}
            loading={retrying}
            onClick={() => onRetry(false)}
          >
            Retry sending
          </Button>
        </div>
      ) : null}
      {stuck ? (
        <Button
          icon={<ArrowClockwise size={16} aria-hidden="true" />}
          loading={retrying}
          onClick={() => onRetry(true)}
        >
          Retry sending…
        </Button>
      ) : null}
      {facts.reply_status === "sending" && !stuck && facts.reply_claimed_at ? (
        <p className="text-small text-fg-tertiary">
          Retry is possible 15 minutes after sending started, if it has not finished by then.
        </p>
      ) : null}
      {facts.reply_retried_by && facts.reply_retried_at ? (
        <p className="text-small text-fg-tertiary">
          Retried by {facts.reply_retried_by}, <LocalTime iso={facts.reply_retried_at} />
        </p>
      ) : null}
      {error ? (
        <Notice tone="danger" headingLevel={null} alert>
          {error}
        </Notice>
      ) : null}
    </Section>
  );
}

function describe(facts: DeliveryFacts, now: number, stuck: boolean): ReactNode {
  switch (facts.reply_status) {
    case "none":
      if (isTestSource(facts.source)) return "Test ticket: replies are never emailed.";
      if (facts.status === "rejected") return "No reply was sent.";
      if (facts.status === "failed") return "Nothing was sent: processing failed.";
      return "Nothing is sent until a person approves the draft.";
    case "pending":
      return "Queued for sending.";
    case "sending": {
      if (!facts.reply_claimed_at) return "Sending.";
      if (stuck) {
        const seconds = (now - new Date(facts.reply_claimed_at).getTime()) / 1000;
        return `Sending has not finished for ${formatShortSpan(seconds)}.`;
      }
      return (
        <>
          Sending since <LocalTime iso={facts.reply_claimed_at} />.
        </>
      );
    }
    case "sent":
      return facts.reply_sent_at ? (
        <>
          Sent <LocalTime iso={facts.reply_sent_at} />.
        </>
      ) : (
        "Sent."
      );
    case "failed":
      return "The reply could not be sent. Nothing reached the customer.";
  }
}
