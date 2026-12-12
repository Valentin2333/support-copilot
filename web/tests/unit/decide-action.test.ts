import { beforeEach, describe, expect, it, vi } from "vitest";
import { type Ticket, ticket as ticketSchema } from "@/lib/schemas";
import awaiting from "../fixtures/ticket-awaiting_approval.json";

// The Server Action's collaborators are replaced, so these tests check its own gates only.
const mocks = vi.hoisted(() => ({
  getSession: vi.fn(),
  getTicket: vi.fn(),
  apiRequest: vi.fn(),
  limitDecision: vi.fn(),
  refresh: vi.fn(),
}));

vi.mock("next/cache", () => ({ refresh: mocks.refresh }));
vi.mock("@/lib/server/session", () => ({ getSession: mocks.getSession }));
vi.mock("@/lib/server/data", () => ({ getTicket: mocks.getTicket }));
vi.mock("@/lib/server/api", () => ({ apiRequest: mocks.apiRequest }));
vi.mock("@/lib/server/limits", () => ({ limitDecision: mocks.limitDecision }));

const { decideTicket } = await import("@/app/(app)/(queue)/tickets/[id]/actions");

const SESSION = { v: 1, sid: "session-1", name: "Dana Reviewer", iat: 0, exp: 0 };
const base: Ticket = ticketSchema.parse(awaiting);
const ID = base.id;

function ticketWith(overrides: Partial<Ticket>): Ticket {
  return { ...base, ...overrides };
}

const moneyTicket = ticketWith({ category: "refund", approval_reasons: ["refund_request"] });
const promiseTicket = ticketWith({
  category: "refund",
  approval_reasons: ["refund_request", "draft_promises_money"],
});
const plainTicket = ticketWith({ category: "order_status", approval_reasons: ["order_not_found"] });

beforeEach(() => {
  vi.clearAllMocks();
  mocks.getSession.mockResolvedValue(SESSION);
  mocks.limitDecision.mockResolvedValue({ ok: true });
  mocks.apiRequest.mockResolvedValue({
    ok: true,
    status: 200,
    data: ticketWith({ status: "approved", decision_action: "approve", final_reply: "Hi" }),
  });
});

describe("decideTicket: money safeguard (ADR 0008, DESIGN 15.6)", () => {
  it("refuses a money-related approval without the money confirmation", async () => {
    mocks.getTicket.mockResolvedValue({ ok: true, status: 200, data: moneyTicket });
    const result = await decideTicket({ ticketId: ID, action: "approve" });
    expect(result).toEqual({ ok: false, kind: "money_confirmation_required" });
    expect(mocks.apiRequest).not.toHaveBeenCalled();
  });

  it("refuses an edited money reply without the money confirmation", async () => {
    mocks.getTicket.mockResolvedValue({ ok: true, status: 200, data: moneyTicket });
    const result = await decideTicket({ ticketId: ID, action: "edit", replyText: "Refund sent." });
    expect(result).toEqual({ ok: false, kind: "money_confirmation_required" });
    expect(mocks.apiRequest).not.toHaveBeenCalled();
  });

  it("refuses a draft that promises money unless the promise box was ticked", async () => {
    mocks.getTicket.mockResolvedValue({ ok: true, status: 200, data: promiseTicket });
    const result = await decideTicket({
      ticketId: ID,
      action: "approve",
      moneyConfirmed: true,
      promiseChecked: false,
    });
    expect(result).toEqual({ ok: false, kind: "money_confirmation_required" });
    expect(mocks.apiRequest).not.toHaveBeenCalled();
  });

  it("checks the ticket on the server, whatever the browser claims", async () => {
    // The browser says nothing about money, but the ticket is money-related now.
    mocks.getTicket.mockResolvedValue({ ok: true, status: 200, data: moneyTicket });
    await decideTicket({ ticketId: ID, action: "approve", moneyConfirmed: false });
    expect(mocks.getTicket).toHaveBeenCalledWith(ID);
    expect(mocks.apiRequest).not.toHaveBeenCalled();
  });

  it("sends a confirmed money approval with the operator as actor", async () => {
    mocks.getTicket.mockResolvedValue({ ok: true, status: 200, data: promiseTicket });
    const result = await decideTicket({
      ticketId: ID,
      action: "approve",
      moneyConfirmed: true,
      promiseChecked: true,
      note: "Photo checked.",
    });
    expect(result.ok).toBe(true);
    expect(mocks.apiRequest).toHaveBeenCalledTimes(1);
    const [path, , options] = mocks.apiRequest.mock.calls[0] ?? [];
    expect(path).toBe(`/tickets/${ID}/decision`);
    expect(options).toMatchObject({
      method: "POST",
      actor: "Dana Reviewer",
      json: { action: "approve", note: "Photo checked." },
    });
  });

  it("approves a ticket with no money involved without a confirmation", async () => {
    mocks.getTicket.mockResolvedValue({ ok: true, status: 200, data: plainTicket });
    const result = await decideTicket({ ticketId: ID, action: "approve" });
    expect(result.ok).toBe(true);
    expect(mocks.apiRequest).toHaveBeenCalledTimes(1);
  });

  it("does not send the decision when the ticket cannot be read again", async () => {
    mocks.getTicket.mockResolvedValue({
      ok: false,
      error: { kind: "not_found", status: 404, detail: null, fieldErrors: [], retryAfterS: null },
    });
    const result = await decideTicket({ ticketId: ID, action: "approve", moneyConfirmed: true });
    expect(result).toEqual({ ok: false, kind: "not_found" });
    expect(mocks.apiRequest).not.toHaveBeenCalled();
  });
});

describe("decideTicket: session, input and limits", () => {
  it("refuses without a session", async () => {
    mocks.getSession.mockResolvedValue(null);
    const result = await decideTicket({ ticketId: ID, action: "reject" });
    expect(result).toEqual({ ok: false, kind: "signed_out" });
    expect(mocks.getTicket).not.toHaveBeenCalled();
    expect(mocks.apiRequest).not.toHaveBeenCalled();
  });

  it.each([
    ["a ticket id that is not a UUID", { ticketId: "../admin", action: "approve" }],
    ["an unknown action", { ticketId: ID, action: "refund" }],
    ["an edit without reply text", { ticketId: ID, action: "edit" }],
    ["reply text on a plain approval", { ticketId: ID, action: "approve", replyText: "x" }],
    [
      "reply text that is too long",
      { ticketId: ID, action: "edit", replyText: "x".repeat(10_001) },
    ],
    ["a note that is too long", { ticketId: ID, action: "reject", note: "x".repeat(2_001) }],
    [
      "a money confirmation that is not a boolean",
      { ticketId: ID, action: "approve", moneyConfirmed: "yes" },
    ],
  ])("refuses %s", async (_label, input) => {
    // biome-ignore lint/suspicious/noExplicitAny: deliberately malformed input from a browser
    const result = await decideTicket(input as any);
    expect(result).toEqual({ ok: false, kind: "invalid_input" });
    expect(mocks.getTicket).not.toHaveBeenCalled();
    expect(mocks.apiRequest).not.toHaveBeenCalled();
  });

  it("refuses when rate-limited", async () => {
    mocks.limitDecision.mockResolvedValue({ ok: false, retryAfterS: 12 });
    const result = await decideTicket({ ticketId: ID, action: "reject" });
    expect(result).toEqual({ ok: false, kind: "rate_limited", retryAfterS: 12 });
    expect(mocks.apiRequest).not.toHaveBeenCalled();
  });

  it("rejects without re-reading the ticket (rejecting sends nothing)", async () => {
    const result = await decideTicket({ ticketId: ID, action: "reject", note: "Phoned." });
    expect(result.ok).toBe(true);
    expect(mocks.getTicket).not.toHaveBeenCalled();
    expect(mocks.apiRequest.mock.calls[0]?.[2]).toMatchObject({
      json: { action: "reject", note: "Phoned." },
    });
  });
});
