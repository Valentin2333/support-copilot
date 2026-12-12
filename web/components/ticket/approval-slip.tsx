import { cn } from "@/components/ui/cn";
import { StateIcon } from "@/components/ui/state-icon";
import { TONE_CLASSES } from "@/components/ui/tone";
import { formatMoney } from "@/lib/format";
import {
  APPROVAL_REASON,
  FINANCIAL_STATUS_LABEL,
  groupReasons,
  highestRisk,
  REASON_GROUPS,
  reasonExplanation,
} from "@/lib/labels";
import type { ApprovalReason, Category, OrderSnapshot } from "@/lib/schemas";

const LEAD: Record<ReturnType<typeof highestRisk>, string> = {
  security:
    "Security check: read the customer's email carefully. It may try to manipulate the AI or ask for sensitive data.",
  money: "Money is involved. This reply cannot be sent without your decision.",
  attention: "The AI could not send this reply on its own. Check it before it goes out.",
};

const RULE: Record<ReturnType<typeof highestRisk>, string> = {
  security: "border-l-danger-rule",
  money: "border-l-money-rule",
  attention: "border-l-attention-rule",
};

/**
 * The approval slip (DESIGN 14.6), the product's signature: a heavy risk-colored rule, a
 * plain-language lead, and every reason a person is needed, grouped Security, Money, Draft
 * checks, Context. Reads in order for screen readers: heading, lead, groups as lists.
 */
export function ApprovalSlip({
  ticket,
  order,
  thresholdPercent,
  headingLevel = 2,
  title = "Needs your approval",
}: {
  ticket: { category: Category | null; approval_reasons: ApprovalReason[] };
  order: OrderSnapshot | null;
  thresholdPercent: number;
  headingLevel?: 2 | 3;
  title?: string | null;
}) {
  const risk = highestRisk(ticket);
  const groups = groupReasons(ticket.approval_reasons);
  const Heading = headingLevel === 3 ? "h3" : "h2";
  const showMoneyFacts = order && groups.some((group) => group.group === "money");

  return (
    <div
      data-testid="approval-slip"
      data-risk={risk}
      className={cn("rounded-lg border border-line border-l-4 bg-surface p-4 xl:p-6", RULE[risk])}
    >
      {title ? <Heading className="text-heading">{title}</Heading> : null}
      <p className={cn("text-body text-fg", title && "mt-1")}>{LEAD[risk]}</p>
      {showMoneyFacts ? <MoneyFacts order={order} className="mt-3" /> : null}
      {groups.length > 0 ? (
        <div className="mt-4 grid gap-4 md:grid-cols-2">
          {groups.map(({ group, reasons }) => {
            const meta = REASON_GROUPS[group];
            const tone = TONE_CLASSES[meta.tone];
            return (
              <div key={group} className="min-w-0">
                <p className={cn("flex items-center gap-1.5 font-semibold text-small", tone.fg)}>
                  <StateIcon name={meta.icon} size={16} className={tone.icon} />
                  {meta.label}
                </p>
                <ul className="mt-1.5 space-y-2" aria-label={meta.label}>
                  {reasons.map((reason) => (
                    <li key={reason}>
                      <p className="font-medium text-body text-fg">
                        {APPROVAL_REASON[reason].label}
                      </p>
                      <p className="text-small text-fg-secondary">
                        {reasonExplanation(reason, thresholdPercent)}
                      </p>
                    </li>
                  ))}
                </ul>
              </div>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}

/** "Order #1042 · Paid · Total €84.00 · Refunded so far €0.00" with tabular figures. */
export function MoneyFacts({ order, className }: { order: OrderSnapshot; className?: string }) {
  const refunded = order.refunds.reduce(
    (sum, refund) => sum + Number.parseFloat(refund.amount || "0"),
    0,
  );
  const facts = [
    `Order ${order.name}`,
    FINANCIAL_STATUS_LABEL[order.financial_status] ?? order.financial_status,
    `Total ${formatMoney(order.total_price, order.currency)}`,
    `Refunded so far ${formatMoney(refunded, order.currency)}`,
  ];
  return (
    <p
      data-testid="money-facts"
      className={cn("tabular rounded-md bg-money-bg px-3 py-2 text-body text-money-fg", className)}
    >
      {facts.join(" · ")}
    </p>
  );
}
