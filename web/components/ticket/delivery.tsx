import { ArrowClockwise } from "@phosphor-icons/react/ssr";
import type { ReactNode } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { LocalTime } from "@/components/ui/local-time";
import { Notice } from "@/components/ui/notice";
import { formatShortSpan, withFullStop } from "@/lib/format";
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

/**
 * An approved email reply the API recorded as not sent, with its reason in `reply_error`
 * (today only demo mode, ADR 0009; DESIGN 16.2, D-49). Never retried from here.
 */
export function isNotEmailed(facts: DeliveryFacts): boolean {
  return (
    facts.reply_status === "none" &&
    !isTestSource(facts.source) &&
    (facts.status === "approved" || facts.status === "auto_approved") &&
    Boolean(facts.reply_error)
  );
}

/**
 * "Not emailed: {reason}" with the API's own leading "not emailed:" removed, so the label is not
 * doubled; "Not emailed." when nothing is left (DESIGN 16.2, D-50).
 */
export function notEmailedText(error: string | null): string {
  const reason = (error ?? "").replace(/^\s*not emailed:\s*/i, "").trim();
  return reason ? `Not emailed: ${withFullStop(reason)}` : "Not emailed.";
}

export function isStuck(facts: DeliveryFacts, now: number): boolean {
  if (facts.reply_status !== "sending" || !facts.reply_claimed_at) return false;
  return now - new Date(facts.reply_claimed_at).getTime() >= STUCK_AFTER_MS;
}

/**
 * Reply delivery (DESIGN 16.2 and 21.3 section 6). Pure: no hooks, so every state can be
 * rendered in unit tests. A failed reply retries without a dialog (nothing reached the
 * customer); a stuck one asks first (`onRetry(true)`), because it may already have been sent.
 * `demoMode` is the API's: its copy says the demo never emails (D-49).
 */
export function DeliverySection({
  facts,
  now,
  onRetry,
  retrying,
  error,
  demoMode = false,
}: {
  facts: DeliveryFacts;
  now: number;
  demoMode?: boolean;
  onRetry: (stuck: boolean) => void;
  retrying: boolean;
  error?: ReactNode;
}) {
  const meta = REPLY_STATUS[facts.reply_status];
  const stuck = isStuck(facts, now);
  const icon = stuck ? "Warning" : isNotEmailed(facts) ? "Info" : meta.icon;
  return (
    <Section title="Reply delivery" testId="delivery">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={stuck ? "attention" : meta.tone} icon={icon}>
          {meta.label}
        </Badge>
        <p className="text-body text-fg-secondary">{describe(facts, now, stuck, demoMode)}</p>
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

function describe(facts: DeliveryFacts, now: number, stuck: boolean, demoMode: boolean): ReactNode {
  switch (facts.reply_status) {
    case "none":
      if (isTestSource(facts.source)) return "Test ticket: replies are never emailed.";
      if (facts.status === "rejected") return "No reply was sent.";
      if (facts.status === "failed") return "Nothing was sent: processing failed.";
      if (isNotEmailed(facts)) {
        return demoMode
          ? "Not emailed: this public demo never sends replies."
          : notEmailedText(facts.reply_error);
      }
      return demoMode
        ? "Demo: replies are never emailed, even after approval."
        : "Nothing is sent until a person approves the draft.";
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
