/**
 * zod schemas for every API response the dashboard reads. Each response is validated at the
 * boundary (lib/server/api.ts), so a contract change shows up as a clear error instead of
 * a broken screen. Mirrors api/app/**\/models.py; unknown keys are stripped.
 */
import { z } from "zod";

export const TICKET_STATUSES = [
  "received",
  "processing",
  "awaiting_approval",
  "auto_approved",
  "approved",
  "rejected",
  "failed",
] as const;
export const CATEGORIES = [
  "order_status",
  "refund",
  "return",
  "product_question",
  "complaint",
  "other",
] as const;
export const SOURCES = ["demo", "n8n", "test_form", "eval"] as const;
export const REPLY_STATUSES = ["none", "pending", "sending", "sent", "failed"] as const;
export const APPROVAL_REASONS = [
  "refund_request",
  "money_in_ticket",
  "money_in_draft",
  "draft_promises_money",
  "complaint",
  "low_confidence",
  "order_not_found",
  "order_email_mismatch",
  "prompt_injection_suspected",
  "invalid_citations",
  "no_citations",
  "category_not_auto_approvable",
  "non_english",
  "draft_unverified_content",
  "mixed_script",
  "credential_language",
  "model_written_reply",
  "unrecognized_request",
  "delivery_overdue",
] as const;
export const ORDER_LOOKUPS = [
  "found",
  "email_mismatch",
  "not_found",
  "found_by_email",
  "none_for_email",
  "not_looked_up",
] as const;

export const ticketStatus = z.enum(TICKET_STATUSES);
export const category = z.enum(CATEGORIES);
export const ticketSource = z.enum(SOURCES);
export const replyStatus = z.enum(REPLY_STATUSES);
export const approvalReason = z.enum(APPROVAL_REASONS);
export const decisionAction = z.enum(["auto", "approve", "edit", "reject"]);

export type TicketStatus = z.infer<typeof ticketStatus>;
export type Category = z.infer<typeof category>;
export type TicketSource = z.infer<typeof ticketSource>;
export type ReplyStatus = z.infer<typeof replyStatus>;
export type ApprovalReason = z.infer<typeof approvalReason>;
export type DecisionAction = z.infer<typeof decisionAction>;
export type OrderLookup = (typeof ORDER_LOOKUPS)[number];

const isoDateTime = z.string().min(1);
const isoDate = z.string().regex(/^\d{4}-\d{2}-\d{2}$/);

export const ticketSummary = z.object({
  id: z.uuid(),
  message_id: z.string(),
  customer_email: z.string(),
  customer_name: z.string().nullable(),
  subject: z.string(),
  source: ticketSource,
  received_at: isoDateTime,
  status: ticketStatus,
  category: category.nullable(),
  confidence: z.number().min(0).max(1).nullable(),
  order_number: z.string().nullable(),
  approval_required: z.boolean().nullable(),
  approval_reasons: z.array(approvalReason),
  // Added to list rows in milestone 8; optional so an older API still validates.
  decision_action: decisionAction.nullable().optional(),
  reply_status: replyStatus.optional(),
  created_at: isoDateTime,
  updated_at: isoDateTime,
  llm_cost_usd: z.number().nullable().optional(),
  // Why a failed ticket failed, when the API knows a structured reason ("llm_budget" today;
  // DESIGN G-16). A plain string so a new reason never makes a ticket unreadable; optional
  // and nullable until every API reports it.
  failure_reason: z.string().nullable().optional(),
});
export type TicketSummary = z.infer<typeof ticketSummary>;

export const ticketPage = z.object({
  items: z.array(ticketSummary),
  next_cursor: z.string().nullable(),
});
export type TicketPage = z.infer<typeof ticketPage>;

export const citation = z.object({
  chunk_id: z.string(),
  doc_slug: z.string(),
  doc_title: z.string(),
  heading: z.string(),
  content: z.string(),
  content_hash: z.string(),
  score: z.number(),
  is_current: z.boolean().nullable().optional(),
});
export type Citation = z.infer<typeof citation>;

export const toolCall = z.object({
  tool: z.string(),
  input: z.record(z.string(), z.unknown()),
  result: z.string(),
});
export type ToolCall = z.infer<typeof toolCall>;

export const llmUsage = z.object({
  calls: z.number().int(),
  prompt_tokens: z.number().int(),
  completion_tokens: z.number().int(),
  total_tokens: z.number().int(),
  tokens_estimated: z.boolean(),
  cost_usd: z.number(),
  calls_without_cost: z.number().int(),
  total_latency_ms: z.number(),
  errors: z.number().int(),
  timeouts: z.number().int(),
  fallback_used: z.boolean(),
  is_mock: z.boolean(),
  models: z.array(z.string()),
});
export type LLMUsage = z.infer<typeof llmUsage>;

export const ticket = ticketSummary.extend({
  body: z.string(),
  intent: z.string().nullable(),
  order_snapshot: z.record(z.string(), z.unknown()).nullable(),
  citations: z.array(citation),
  tool_calls: z.array(toolCall),
  decision_summary: z.string().nullable(),
  draft_reply: z.string().nullable(),
  final_reply: z.string().nullable(),
  decision_action: decisionAction.nullable(),
  decided_by: z.string().nullable(),
  decided_at: isoDateTime.nullable(),
  decision_note: z.string().nullable(),
  error: z.string().nullable(),
  reprocessed_by: z.string().nullable().optional(),
  reprocessed_at: isoDateTime.nullable().optional(),
  reply_status: replyStatus,
  reply_claimed_at: isoDateTime.nullable(),
  reply_sent_at: isoDateTime.nullable(),
  reply_error: z.string().nullable(),
  reply_retried_by: z.string().nullable().optional(),
  reply_retried_at: isoDateTime.nullable().optional(),
  llm_usage: llmUsage.nullable().optional(),
  order_lookup: z.enum(ORDER_LOOKUPS).nullable().optional(),
});
export type Ticket = z.infer<typeof ticket>;

export const ticketCounts = z.object({
  total: z.number().int(),
  by_status: z.partialRecord(ticketStatus, z.number().int()),
  replies_failed: z.number().int(),
  replies_stuck: z.number().int(),
});
export type TicketCounts = z.infer<typeof ticketCounts>;

/** The daily LLM budget (api/app/dashboard/routes.py `LLMBudget`, ADR 0009). */
export const llmBudget = z.object({
  daily_budget_usd: z.number(),
  /** False in mock mode: nothing is spent, so no budget UI is shown (D-49). */
  applies: z.boolean(),
  /** Null when the API could not read today's spend. */
  spent_today_usd: z.number().nullable(),
  unpriced_calls_today: z.number().int().nullable(),
  /** Null when unknown; only `true` shows the budget-reached states. */
  reached: z.boolean().nullable(),
  resets_at: isoDateTime,
});
export type LLMBudget = z.infer<typeof llmBudget>;

export const dashboardConfig = z.object({
  auto_approve_threshold: z.number().min(0).max(1),
  llm_mock: z.boolean(),
  test_form_max_per_hour: z.number().int(),
  test_form_max_per_day: z.number().int(),
  // Milestone 9 (ADR 0009). Defaults keep an older API readable: no demo, no budget UI.
  demo_mode: z.boolean().default(false),
  demo_reset_at: isoDateTime.nullable().default(null),
  llm_budget: llmBudget.nullable().default(null),
});
export type DashboardConfig = z.infer<typeof dashboardConfig>;

export const intakeResult = z.object({
  ticket_id: z.uuid(),
  created: z.boolean(),
  status: ticketStatus,
});
export type IntakeResult = z.infer<typeof intakeResult>;

/** The snapshot is stored as loose JSON; only the fields the order section shows are read. */
const money = z.union([z.string(), z.number()]).transform((value) => String(value));
export const orderSnapshot = z.object({
  name: z.string(),
  order_number: z.number().optional(),
  email: z.string().optional(),
  created_at: isoDateTime,
  currency: z.string().length(3),
  financial_status: z.string(),
  fulfillment_status: z.string().nullable(),
  cancelled_at: isoDateTime.nullable().optional(),
  cancel_reason: z.string().nullable().optional(),
  line_items: z.array(
    z.object({
      id: z.number().optional(),
      title: z.string(),
      variant_title: z.string().nullable().optional(),
      quantity: z.number(),
      price: money,
    }),
  ),
  total_price: money,
  total_discounts: money.optional(),
  total_shipping_price: money.optional(),
  discount_codes: z
    .array(z.object({ code: z.string(), amount: money, type: z.string() }))
    .default([]),
  fulfillments: z
    .array(
      z.object({
        id: z.number().optional(),
        status: z.string(),
        tracking_company: z.string().nullable(),
        tracking_number: z.string().nullable(),
        tracking_url: z.string().nullable(),
        shipment_status: z.string().nullable(),
        estimated_delivery_at: z.string().nullable(),
        delivered_at: isoDateTime.nullable(),
      }),
    )
    .default([]),
  refunds: z
    .array(
      z.object({
        id: z.number().optional(),
        created_at: isoDateTime,
        note: z.string(),
        amount: money,
      }),
    )
    .default([]),
});
export type OrderSnapshot = z.infer<typeof orderSnapshot>;

// --- /stats ---------------------------------------------------------------------------

const rate = z.number().nullable();

export const stats = z.object({
  window: z.object({ days: z.number().int(), since: isoDateTime, until: isoDateTime }),
  tickets: z.object({
    total: z.number().int(),
    by_status: z.record(z.string(), z.number().int()),
    by_category: z.record(z.string(), z.number().int()),
    by_reply_status: z.record(z.string(), z.number().int()),
  }),
  approvals: z.object({
    auto_approved: z.number().int(),
    approved: z.number().int(),
    edited: z.number().int(),
    rejected: z.number().int(),
    pending: z.number().int(),
    approval_rate: rate,
    auto_approval_rate: rate,
    edit_rate: rate,
    rejection_rate: rate,
    turnaround_p50_s: z.number().nullable(),
    turnaround_p95_s: z.number().nullable(),
  }),
  llm: z.object({
    calls: z.number().int(),
    mock_calls: z.number().int(),
    mock_estimated_tokens: z.number().int(),
    error_rate: rate,
    timeout_rate: rate,
    fallback_rate: rate,
    latency_p50_ms: z.number().nullable(),
    latency_p95_ms: z.number().nullable(),
    prompt_tokens: z.number().int(),
    completion_tokens: z.number().int(),
    total_tokens: z.number().int(),
    cost_usd: z.number(),
    calls_without_cost: z.number().int(),
    tickets_with_calls: z.number().int(),
    cost_per_ticket_usd: z.number().nullable(),
    by_model: z.array(
      z.object({
        model: z.string(),
        provider: z.string().nullable(),
        is_mock: z.boolean(),
        calls: z.number().int(),
        errors: z.number().int(),
        timeouts: z.number().int(),
        fallbacks: z.number().int(),
        prompt_tokens: z.number().int(),
        completion_tokens: z.number().int(),
        total_tokens: z.number().int(),
        cost_usd: z.number(),
        calls_without_cost: z.number().int(),
        latency_p50_ms: z.number().nullable(),
        latency_p95_ms: z.number().nullable(),
      }),
    ),
  }),
  daily: z.array(
    z.object({
      day: isoDate,
      tickets: z.number().int(),
      llm_calls: z.number().int(),
      mock_calls: z.number().int(),
      cost_usd: z.number(),
      approval_rate: rate,
    }),
  ),
});
export type Stats = z.infer<typeof stats>;
export type ModelStats = Stats["llm"]["by_model"][number];

// --- /reports/weekly --------------------------------------------------------------------

export const weekState = z.enum(["partial", "open", "complete"]);
export type WeekState = z.infer<typeof weekState>;

const countShare = z.object({ key: z.string(), count: z.number().int(), share: rate });
export type CountShare = z.infer<typeof countShare>;

export const weeklyMetrics = z.object({
  report_version: z.number().int(),
  week: z.object({
    start: isoDate,
    end: isoDate,
    generated_at: isoDateTime,
    state: weekState,
    grace_days: z.number().int(),
    closes_at: isoDateTime,
    is_complete: z.boolean(),
  }),
  volume: z.object({
    tickets: z.number().int(),
    previous_week_tickets: z.number().int(),
    change: z.number().int(),
    change_rate: rate,
    by_day: z.array(z.object({ day: isoDate, tickets: z.number().int() })),
    by_status: z.record(z.string(), z.number().int()),
    by_source: z.record(z.string(), z.number().int()),
  }),
  top_issues: z.object({
    categories: z.array(countShare),
    approval_reasons: z.array(countShare),
    tickets_with_reasons: z.number().int(),
  }),
  approvals: z.object({
    auto_approved: z.number().int(),
    approved: z.number().int(),
    edited: z.number().int(),
    rejected: z.number().int(),
    pending: z.number().int(),
    approval_rate: rate,
    auto_approval_rate: rate,
    edit_rate: rate,
    rejection_rate: rate,
    decision_time_p50_s: z.number().nullable(),
    decision_time_p90_s: z.number().nullable(),
  }),
  delivery: z.object({
    by_reply_status: z.record(z.string(), z.number().int()),
    to_send: z.number().int(),
    sent_rate: rate,
    failed_rate: rate,
  }),
  llm: z.object({
    calls: z.number().int(),
    errors: z.number().int(),
    timeouts: z.number().int(),
    error_rate: rate,
    timeout_rate: rate,
    fallback_rate: rate,
    latency_p50_ms: z.number().nullable(),
    latency_p95_ms: z.number().nullable(),
    prompt_tokens: z.number().int(),
    completion_tokens: z.number().int(),
    cost_usd: z.number().nullable(),
    calls_without_cost: z.number().int(),
    tickets_with_calls: z.number().int(),
    cost_per_ticket_usd: z.number().nullable(),
    cost_per_ticket_is_lower_bound: z.boolean(),
    by_model: z.array(
      z.object({
        model: z.string(),
        calls: z.number().int(),
        errors: z.number().int(),
        timeouts: z.number().int(),
        cost_usd: z.number().nullable(),
        calls_without_cost: z.number().int(),
        latency_p50_ms: z.number().nullable(),
      }),
    ),
  }),
  mock_llm: z.object({
    calls: z.number().int(),
    estimated_tokens: z.number().int(),
    tickets_with_calls: z.number().int(),
  }),
  failures: z.object({
    failed: z.number().int(),
    failure_rate: rate,
    ticket_ids: z.array(z.string()),
  }),
});
export type WeeklyMetrics = z.infer<typeof weeklyMetrics>;

export const weeklyReportSummary = z.object({
  week_start: isoDate,
  generated_at: isoDateTime,
  is_complete: z.boolean(),
  report_version: z.number().int(),
  outdated: z.boolean(),
});
export type WeeklyReportSummary = z.infer<typeof weeklyReportSummary>;

export const weeklyReportList = z.array(weeklyReportSummary);

export const weeklyReport = weeklyReportSummary.extend({
  metrics: weeklyMetrics.nullable(),
  markdown: z.string(),
});
export type WeeklyReport = z.infer<typeof weeklyReport>;

/** FastAPI error bodies: `detail` is a string, or a list of validation errors. */
export const apiErrorBody = z.object({
  detail: z.union([
    z.string(),
    z.array(
      z.object({
        loc: z.array(z.union([z.string(), z.number()])).optional(),
        msg: z.string(),
        type: z.string().optional(),
      }),
    ),
  ]),
});
