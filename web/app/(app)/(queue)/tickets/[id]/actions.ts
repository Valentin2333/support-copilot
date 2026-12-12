"use server";

import { refresh } from "next/cache";
import { z } from "zod";
import type { ActionResult } from "@/lib/action-result";
import { isMoneyRelated } from "@/lib/labels";
import { ticket as ticketSchema } from "@/lib/schemas";
import { type ApiFailure, apiRequest } from "@/lib/server/api";
import { getTicket } from "@/lib/server/data";
import { limitDecision } from "@/lib/server/limits";
import { getSession } from "@/lib/server/session";

/**
 * Ticket changes: approve, edit, reject, retry a reply, reprocess a failed ticket. Each one
 * checks the session again, rate-limits, validates its input with zod, and sends the
 * operator's name as X-Copilot-Actor. Money safeguard, enforced here as well as in the UI:
 * a money-related approval must come from the money dialog, and a draft that promises money
 * must have the "I have checked the promise" box ticked. The API also refuses to send any
 * reply without a person's decision.
 */

const decisionInput = z
  .object({
    ticketId: z.uuid(),
    action: z.enum(["approve", "edit", "reject"]),
    replyText: z.string().trim().min(1).max(10_000).optional(),
    note: z.string().trim().max(2_000).optional(),
    moneyConfirmed: z.boolean().default(false),
    promiseChecked: z.boolean().default(false),
  })
  .refine((input) => (input.action === "edit") === (input.replyText !== undefined), {
    message: "reply text is required for edits and only for edits",
  });

export type DecisionInput = z.input<typeof decisionInput>;

export async function decideTicket(raw: DecisionInput): Promise<ActionResult> {
  const session = await getSession();
  if (!session) return { ok: false, kind: "signed_out" };
  const parsed = decisionInput.safeParse(raw);
  if (!parsed.success) return { ok: false, kind: "invalid_input" };
  const input = parsed.data;

  const limit = await limitDecision(session.sid);
  if (!limit.ok) return { ok: false, kind: "rate_limited", retryAfterS: limit.retryAfterS };

  if (input.action !== "reject") {
    const current = await getTicket(input.ticketId);
    if (!current.ok) return { ok: false, kind: current.error.kind };
    if (isMoneyRelated(current.data) && !input.moneyConfirmed) {
      return { ok: false, kind: "money_confirmation_required" };
    }
    const promises = current.data.approval_reasons.includes("draft_promises_money");
    if (promises && !input.promiseChecked)
      return { ok: false, kind: "money_confirmation_required" };
  }

  const note = input.note ? input.note : undefined;
  const result = await apiRequest(`/tickets/${input.ticketId}/decision`, ticketSchema, {
    method: "POST",
    actor: session.name,
    json: {
      action: input.action,
      ...(input.action === "edit" ? { reply_text: input.replyText } : {}),
      ...(note ? { note } : {}),
    },
    timeoutMs: 30_000,
  });
  if (!result.ok) return apiFailure(result.error);
  refresh();
  return { ok: true, ticket: summaryOf(result.data) };
}

const ticketIdInput = z.object({ ticketId: z.uuid() });

export async function retryReply(raw: { ticketId: string }): Promise<ActionResult> {
  const session = await getSession();
  if (!session) return { ok: false, kind: "signed_out" };
  const parsed = ticketIdInput.safeParse(raw);
  if (!parsed.success) return { ok: false, kind: "invalid_input" };
  const limit = await limitDecision(session.sid);
  if (!limit.ok) return { ok: false, kind: "rate_limited", retryAfterS: limit.retryAfterS };

  const result = await apiRequest(`/tickets/${parsed.data.ticketId}/reply/retry`, ticketSchema, {
    method: "POST",
    actor: session.name,
  });
  if (!result.ok) return apiFailure(result.error);
  refresh();
  return { ok: true, ticket: summaryOf(result.data) };
}

export async function reprocessTicket(raw: { ticketId: string }): Promise<ActionResult> {
  const session = await getSession();
  if (!session) return { ok: false, kind: "signed_out" };
  const parsed = ticketIdInput.safeParse(raw);
  if (!parsed.success) return { ok: false, kind: "invalid_input" };
  const limit = await limitDecision(session.sid);
  if (!limit.ok) return { ok: false, kind: "rate_limited", retryAfterS: limit.retryAfterS };

  const result = await apiRequest(`/tickets/${parsed.data.ticketId}/reprocess`, ticketSchema, {
    method: "POST",
    actor: session.name,
  });
  if (!result.ok) return apiFailure(result.error);
  refresh();
  return { ok: true, ticket: summaryOf(result.data) };
}

function summaryOf(ticket: z.infer<typeof ticketSchema>) {
  return {
    id: ticket.id,
    status: ticket.status,
    decision_action: ticket.decision_action,
    reply_status: ticket.reply_status,
  };
}

function apiFailure(error: ApiFailure): ActionResult {
  return {
    ok: false,
    kind: error.kind,
    detail: error.detail,
    ...(error.retryAfterS === null ? {} : { retryAfterS: error.retryAfterS }),
  };
}
