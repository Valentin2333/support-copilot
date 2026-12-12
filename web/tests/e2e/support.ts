import { execFileSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import { expect, type Page } from "@playwright/test";
import { signedHeaders } from "../../lib/webhook-signing";

/**
 * Talks to the API directly to set up tickets for the browser tests: signed test-form and
 * n8n emails, the outbox (to produce real delivery states), and reads with the dashboard
 * token. Secrets come from the environment the API and the dashboard were started with.
 */
function env(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`${name} must be set for the end-to-end tests (see web/README.md)`);
  return value;
}

export const OPERATOR = "Dana Reviewer";
export const password = () => env("DASHBOARD_PASSWORD");
const apiUrl = () => (process.env.DASHBOARD_API_URL ?? "http://127.0.0.1:8100").replace(/\/+$/, "");

async function signedPost(path: string, secretName: string, payload: unknown) {
  const body = JSON.stringify(payload);
  const headers = await signedHeaders(env(secretName), "POST", path, body);
  const response = await fetch(`${apiUrl()}${path}`, {
    method: "POST",
    headers: { ...headers, "Content-Type": "application/json" },
    body,
  });
  const json = await response.json().catch(() => null);
  if (!response.ok) throw new Error(`POST ${path} → ${response.status} ${JSON.stringify(json)}`);
  return json;
}

export type Email = { from_email: string; from_name?: string; subject: string; text: string };

export const EMAILS = {
  /** Unknown order: needs approval, nothing about money. */
  unknownOrder: {
    from_email: "rachel.kim@example.com",
    from_name: "Rachel Kim",
    subject: "Order #9999 hasn't arrived",
    text: "Hi, where is my order #9999? It should have arrived by now.\n\nRachel",
  },
  /** A refund request on a seeded order: money-related. */
  refund: {
    from_email: "aoife.byrne@example.com",
    from_name: "Aoife Byrne",
    subject: "Chipped mug in my order #1047",
    text: "Hello, one of the four Moss Glaze mugs from order #1047 arrived with a chipped rim. I'd like my money back for that mug please, I don't need a replacement.\n\nAoife",
  },
} satisfies Record<string, Email>;

function uniqueSubject(email: Email, tag: string): Email {
  return { ...email, subject: `${email.subject} [e2e ${tag} ${randomUUID().slice(0, 8)}]` };
}

export async function createTestFormTicket(email: Email, tag: string) {
  const unique = uniqueSubject(email, tag);
  const result = await signedPost("/webhooks/test-form", "TEST_FORM_SECRET", {
    message_id: `e2e-${randomUUID()}@support-copilot.local`,
    from_name: null,
    ...unique,
  });
  return { id: result.ticket_id as string, subject: unique.subject };
}

/** An email as n8n sends it: the only source whose replies go through the outbox. */
export async function createN8nTicket(email: Email, tag: string) {
  const unique = uniqueSubject(email, tag);
  const result = await signedPost("/webhooks/email", "WEBHOOK_SECRET", {
    message_id: `e2e-${randomUUID()}@mail.example`,
    source: "n8n",
    from_name: null,
    ...unique,
  });
  return { id: result.ticket_id as string, subject: unique.subject };
}

export async function getTicket(id: string): Promise<Record<string, unknown>> {
  const response = await fetch(`${apiUrl()}/tickets/${id}`, {
    headers: { Authorization: `Bearer ${env("DASHBOARD_API_TOKEN")}` },
  });
  if (!response.ok) throw new Error(`GET /tickets/${id} → ${response.status}`);
  return response.json();
}

/** The live counts behind the Inbox badge (`GET /tickets/summary`). */
export async function getSummary(): Promise<{ by_status: Record<string, number> }> {
  const response = await fetch(`${apiUrl()}/tickets/summary`, {
    headers: { Authorization: `Bearer ${env("DASHBOARD_API_TOKEN")}` },
  });
  if (!response.ok) throw new Error(`GET /tickets/summary → ${response.status}`);
  return response.json();
}

/**
 * Test setup only: one SQL statement against the local database container, for states the
 * API cannot produce on demand (a stuck ticket, a draft that promises money).
 */
export function runSql(statement: string) {
  const container = process.env.E2E_DB_CONTAINER ?? "support-copilot-db-1";
  execFileSync("docker", [
    "exec",
    container,
    "psql",
    "-U",
    "copilot",
    "-d",
    process.env.E2E_DB_NAME ?? "copilot",
    "-v",
    "ON_ERROR_STOP=1",
    "-c",
    statement,
  ]);
}

/** Waits until the agent has finished with the ticket. */
export async function waitUntilProcessed(id: string) {
  await expect
    .poll(async () => (await getTicket(id)).status, {
      timeout: 45_000,
      intervals: [250, 500, 1000],
    })
    .not.toMatch(/^(received|processing)$/);
  return getTicket(id);
}

/** Claims the ticket's approved reply through the outbox and reports that sending failed. */
export async function failDelivery(ticketId: string, error: string) {
  const claimId = randomUUID();
  const claimed = (await signedPost("/outbox/claim", "OUTBOX_SECRET", {
    claim_id: claimId,
    limit: 20,
  })) as Array<{
    ticket_id: string;
  }>;
  const mine = claimed.find((reply) => reply.ticket_id === ticketId);
  if (!mine) throw new Error(`the outbox did not hand out ticket ${ticketId}`);
  for (const reply of claimed) {
    await signedPost(`/outbox/${reply.ticket_id}/result`, "OUTBOX_SECRET", {
      claim_id: claimId,
      sent: false,
      error: reply.ticket_id === ticketId ? error : "released by the dashboard end-to-end tests",
    });
  }
}

export async function openTicket(page: Page, id: string) {
  await page.goto(`/tickets/${id}`);
  await expect(page.locator("#ticket-subject")).toBeVisible();
  // Hydrated: buttons rendered on the server only act once React has attached.
  await page.waitForLoadState("networkidle");
}
