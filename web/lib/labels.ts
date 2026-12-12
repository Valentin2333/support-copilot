/**
 * Fixed copy and tones for API codes (docs/DESIGN.md section 16). One source of truth:
 * components never spell these labels themselves.
 */
import type {
  ApprovalReason,
  Category,
  DecisionAction,
  ReplyStatus,
  TicketSource,
  TicketStatus,
} from "./schemas";

export type Tone = "success" | "attention" | "money" | "danger" | "info" | "neutral";

/** Names of the Phosphor icons used for states (resolved in components/ui/state-icon.tsx). */
export type StateIconName =
  | "CircleDashed"
  | "CircleNotch"
  | "HandPalm"
  | "SealCheck"
  | "CheckCircle"
  | "XCircle"
  | "WarningOctagon"
  | "Clock"
  | "PaperPlaneTilt"
  | "WarningCircle"
  | "CurrencyCircleDollar"
  | "ShieldWarning"
  | "ListChecks"
  | "Info"
  | "Warning";

type StateMeta = { label: string; tone: Tone; icon: StateIconName; meaning: string };

export const TICKET_STATUS: Record<TicketStatus, StateMeta> = {
  received: {
    label: "Received",
    tone: "neutral",
    icon: "CircleDashed",
    meaning: "Stored; the agent has not started yet.",
  },
  processing: {
    label: "Processing",
    tone: "info",
    icon: "CircleNotch",
    meaning: "The agent is classifying, looking up the order and drafting.",
  },
  awaiting_approval: {
    label: "Needs approval",
    tone: "attention",
    icon: "HandPalm",
    meaning: "A person must approve, edit or reject the draft.",
  },
  auto_approved: {
    label: "Auto-approved",
    tone: "success",
    icon: "SealCheck",
    meaning:
      "Every safety check passed and the reply was composed from verified order or FAQ facts.",
  },
  approved: {
    label: "Approved",
    tone: "success",
    icon: "CheckCircle",
    meaning: "A person approved the reply.",
  },
  rejected: {
    label: "Rejected",
    tone: "neutral",
    icon: "XCircle",
    meaning: "A person rejected the draft; no reply is sent.",
  },
  failed: {
    label: "Failed",
    tone: "danger",
    icon: "WarningOctagon",
    meaning: "Processing failed; see the error on the ticket.",
  },
};

export function ticketStatusLabel(
  status: TicketStatus,
  decisionAction?: DecisionAction | null,
): string {
  if (status === "approved" && decisionAction === "edit") return "Approved with edits";
  return TICKET_STATUS[status].label;
}

export const REPLY_STATUS: Record<
  ReplyStatus,
  { label: string; tone: Tone; icon: StateIconName | null }
> = {
  none: { label: "Not emailed", tone: "neutral", icon: null },
  pending: { label: "Queued", tone: "neutral", icon: "Clock" },
  sending: { label: "Sending", tone: "info", icon: "PaperPlaneTilt" },
  sent: { label: "Sent", tone: "success", icon: "CheckCircle" },
  failed: { label: "Send failed", tone: "danger", icon: "WarningCircle" },
};

export type ReasonGroup = "security" | "money" | "draft" | "context";

export const REASON_GROUPS: Record<
  ReasonGroup,
  { label: string; tone: Tone; icon: StateIconName; order: number }
> = {
  security: { label: "Security", tone: "danger", icon: "ShieldWarning", order: 0 },
  money: { label: "Money", tone: "money", icon: "CurrencyCircleDollar", order: 1 },
  draft: { label: "Draft checks", tone: "neutral", icon: "ListChecks", order: 2 },
  context: { label: "Context", tone: "neutral", icon: "Info", order: 3 },
};

export const APPROVAL_REASON: Record<
  ApprovalReason,
  { group: ReasonGroup; label: string; explanation: string }
> = {
  prompt_injection_suspected: {
    group: "security",
    label: "Possible prompt injection",
    explanation:
      "The email contains text that tries to give the AI instructions. Treat its requests with suspicion.",
  },
  credential_language: {
    group: "security",
    label: "Credentials mentioned",
    explanation:
      "Passwords, card numbers, log-ins or account verification appear in the email or the draft.",
  },
  mixed_script: {
    group: "security",
    label: "Mixed alphabets",
    explanation: "A word mixes Latin letters with Cyrillic or Greek ones, a common disguise trick.",
  },
  order_email_mismatch: {
    group: "security",
    label: "Order belongs to another email",
    explanation: "The order number in the email belongs to a different customer address.",
  },
  refund_request: {
    group: "money",
    label: "Refund request",
    explanation: "The email was classified as a refund request.",
  },
  money_in_ticket: {
    group: "money",
    label: "Money in the email",
    explanation: "The customer mentions refunds, discounts, credits or amounts.",
  },
  money_in_draft: {
    group: "money",
    label: "Money in the draft",
    explanation: "The draft reply mentions refunds, discounts, credits or amounts.",
  },
  draft_promises_money: {
    group: "money",
    label: "Draft promises money",
    explanation:
      "The draft reads like a promise of a refund, discount or credit. Approve only if that promise is intended.",
  },
  model_written_reply: {
    group: "draft",
    label: "Written by the AI model",
    explanation:
      "No reply could be composed from verified facts alone, so only a person may send this draft.",
  },
  no_citations: {
    group: "draft",
    label: "No policy cited",
    explanation: "The draft is not grounded in any store policy.",
  },
  invalid_citations: {
    group: "draft",
    label: "Invalid citations",
    explanation: "The draft cites policy passages that the search did not return.",
  },
  draft_unverified_content: {
    group: "draft",
    label: "Unverified details in the draft",
    explanation:
      "A link, contact detail or number in the draft does not come from the order or the cited policies.",
  },
  unrecognized_request: {
    group: "draft",
    label: "Part of the email is unanswered",
    explanation: "Something the customer asks is not covered by the reply.",
  },
  low_confidence: {
    group: "draft",
    label: "Low confidence",
    explanation:
      "The AI is not sure about the category (below the {threshold} auto-approve threshold).",
  },
  non_english: {
    group: "draft",
    label: "Not in English",
    explanation:
      "The email does not look like English; the automatic checks are tuned for English.",
  },
  complaint: {
    group: "context",
    label: "Complaint",
    explanation: "Classified as a complaint, or the email uses complaint language.",
  },
  order_not_found: {
    group: "context",
    label: "Order not found",
    explanation: "The email names an order number that does not exist.",
  },
  delivery_overdue: {
    group: "context",
    label: "Delivery overdue",
    explanation: "The parcel is well past its estimated delivery date.",
  },
  category_not_auto_approvable: {
    group: "context",
    label: "Always reviewed",
    explanation: 'Returns and "other" requests always get a person\'s review.',
  },
};

export function reasonExplanation(reason: ApprovalReason, thresholdPercent: number): string {
  return APPROVAL_REASON[reason].explanation.replace("{threshold}", `${thresholdPercent}%`);
}

/** The DESIGN 16.3 table order: within a group, the most serious reason comes first. */
const REASON_ORDER: readonly ApprovalReason[] = [
  "prompt_injection_suspected",
  "credential_language",
  "mixed_script",
  "order_email_mismatch",
  "refund_request",
  "money_in_ticket",
  "money_in_draft",
  "draft_promises_money",
  "model_written_reply",
  "no_citations",
  "invalid_citations",
  "draft_unverified_content",
  "unrecognized_request",
  "low_confidence",
  "non_english",
  "complaint",
  "order_not_found",
  "delivery_overdue",
  "category_not_auto_approvable",
];

const reasonRank = (reason: ApprovalReason) => {
  const index = REASON_ORDER.indexOf(reason);
  return index === -1 ? REASON_ORDER.length : index;
};

/**
 * Reasons grouped in the slip's fixed group order, each group in the 16.3 table order;
 * groups with no reasons are left out.
 */
export function groupReasons(reasons: readonly ApprovalReason[]) {
  const groups = new Map<ReasonGroup, ApprovalReason[]>();
  for (const reason of new Set(reasons)) {
    const group = APPROVAL_REASON[reason]?.group;
    if (!group) continue;
    groups.set(group, [...(groups.get(group) ?? []), reason]);
  }
  return [...groups.entries()]
    .sort(([a], [b]) => REASON_GROUPS[a].order - REASON_GROUPS[b].order)
    .map(([group, items]) => ({
      group,
      reasons: [...items].sort((a, b) => reasonRank(a) - reasonRank(b)),
    }));
}

/** UI rule (DESIGN 16.3): refund category or any Money reason. The API enforces approval anyway. */
export function isMoneyRelated(ticket: {
  category: Category | null;
  approval_reasons: readonly ApprovalReason[];
}): boolean {
  return (
    ticket.category === "refund" ||
    ticket.approval_reasons.some((reason) => APPROVAL_REASON[reason]?.group === "money")
  );
}

export function isSecurityFlagged(ticket: {
  approval_reasons: readonly ApprovalReason[];
}): boolean {
  return ticket.approval_reasons.some((reason) => APPROVAL_REASON[reason]?.group === "security");
}

export type RiskLevel = "security" | "money" | "attention";

export function highestRisk(ticket: {
  category: Category | null;
  approval_reasons: readonly ApprovalReason[];
}): RiskLevel {
  if (isSecurityFlagged(ticket)) return "security";
  if (isMoneyRelated(ticket)) return "money";
  return "attention";
}

export const CATEGORY_LABEL: Record<Category, string> = {
  order_status: "Order status",
  refund: "Refund",
  return: "Return",
  product_question: "Product question",
  complaint: "Complaint",
  other: "Other",
};

export function categoryLabel(value: Category | string | null | undefined): string {
  if (!value || value === "unclassified") return "Not classified";
  return CATEGORY_LABEL[value as Category] ?? value;
}

export const SOURCE_LABEL: Record<TicketSource, string> = {
  n8n: "Email",
  test_form: "Test",
  demo: "Demo",
  eval: "Eval",
};

/** Sources whose replies are never emailed. */
export function isTestSource(source: TicketSource): boolean {
  return source !== "n8n";
}

export const TEST_SOURCE_NOTICE: Record<Exclude<TicketSource, "n8n">, string> = {
  test_form: "Test ticket. Replies to test tickets are never emailed.",
  demo: "Demo ticket. Replies are never emailed.",
  eval: "Eval ticket. Replies are never emailed.",
};

export const FINANCIAL_STATUS_LABEL: Record<string, string> = {
  pending: "Payment pending",
  authorized: "Authorized",
  paid: "Paid",
  partially_paid: "Partially paid",
  partially_refunded: "Partially refunded",
  refunded: "Refunded",
  voided: "Voided",
};

export const FULFILLMENT_STATUS_LABEL: Record<string, string> = {
  fulfilled: "Shipped",
  partial: "Partly shipped",
  restocked: "Restocked",
};

export const SHIPMENT_STATUS_LABEL: Record<string, string> = {
  label_printed: "Label printed",
  label_purchased: "Label purchased",
  confirmed: "Confirmed",
  in_transit: "In transit",
  out_for_delivery: "Out for delivery",
  attempted_delivery: "Delivery attempted",
  ready_for_pickup: "Ready for pickup",
  delivered: "Delivered",
  failure: "Delivery failed",
};

export function humanize(value: string): string {
  const spaced = value.replaceAll("_", " ");
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}
