"use server";

import { intakeResult } from "@/lib/schemas";
import { apiRequest } from "@/lib/server/api";
import { testFormSecret } from "@/lib/server/env";
import { limitTestEmail } from "@/lib/server/limits";
import { getSession } from "@/lib/server/session";
import {
  type FieldErrors,
  isFormField,
  retryAfterMinutes,
  type TestEmailResult,
  type TestEmailValues,
  validateTestEmail,
} from "@/lib/test-email";
import { signedHeaders, TEST_FORM_PATH } from "@/lib/webhook-signing";

/**
 * Creates a test ticket through the API's own route for the test form. The body is built
 * once, signed with TEST_FORM_SECRET (never n8n's WEBHOOK_SECRET) and sent byte for byte as
 * signed. There is no `source` field: the route sets 'test_form' itself, and its replies are
 * never emailed.
 */
export async function createTestEmail(values: TestEmailValues): Promise<TestEmailResult> {
  const session = await getSession();
  if (!session) {
    return refusal(
      "danger",
      "Your session ended",
      "Sign in again to continue. Your text was not sent.",
    );
  }
  const checked = validateTestEmail({
    from_email: String(values?.from_email ?? ""),
    from_name: String(values?.from_name ?? ""),
    subject: String(values?.subject ?? ""),
    text: String(values?.text ?? ""),
  });
  if (!checked.ok) return { ok: false, fieldErrors: checked.errors, notice: null };

  const limit = await limitTestEmail(session.sid);
  if (!limit.ok) {
    return refusal(
      "attention",
      "Too many test emails in a short time",
      `No ticket was created. Wait ${limit.retryAfterS} seconds, then try again. Your text is kept.`,
    );
  }

  const secret = testFormSecret();
  if (!secret) {
    return refusal(
      "danger",
      "The test form is not configured",
      "Set TEST_FORM_SECRET on both the dashboard and the API. No ticket was created.",
    );
  }

  const input = checked.data;
  const body = JSON.stringify({
    message_id: `test-form-${crypto.randomUUID()}@support-copilot.local`,
    from_email: input.from_email,
    from_name: input.from_name || null,
    subject: input.subject,
    text: input.text,
  });
  const headers = await signedHeaders(secret, "POST", TEST_FORM_PATH, body);
  const result = await apiRequest(TEST_FORM_PATH, intakeResult, {
    method: "POST",
    rawBody: { body, headers },
    withToken: false,
    timeoutMs: 15_000,
  });
  if (result.ok) return { ok: true, ticketId: result.data.ticket_id, created: result.data.created };

  const error = result.error;
  switch (error.kind) {
    case "rate_limited":
      return refusal(
        "attention",
        "The test form has reached its limit for now",
        `No ticket was created. Try again in about ${retryAfterMinutes(error.retryAfterS)} minutes. Your text is kept.`,
      );
    case "validation": {
      const fieldErrors: FieldErrors = {};
      for (const item of error.fieldErrors) {
        if (isFormField(item.field)) fieldErrors[item.field] ??= apiFieldMessage(item.message);
      }
      if (Object.keys(fieldErrors).length > 0) return { ok: false, fieldErrors, notice: null };
      return refusal(
        "danger",
        "The API refused this email",
        `${error.detail ?? "Check the fields and try again."}`,
      );
    }
    case "unavailable":
      return refusal(
        "danger",
        error.detail?.includes("turned off")
          ? "The test form is turned off"
          : "Support Copilot can't reach its database right now",
        error.detail?.includes("turned off")
          ? "No ticket was created. An operator can turn it on in the API settings."
          : "No ticket was created. Your text is kept; try again in a moment.",
      );
    case "not_configured":
      return refusal(
        "danger",
        "The API refused the test form's signature",
        "Check that TEST_FORM_SECRET is the same on the dashboard and the API. No ticket was created.",
      );
    case "unreachable":
      return refusal(
        "danger",
        "Can't reach the Support Copilot API",
        "Check that the API is running, then try again. Your text is kept.",
      );
    default:
      return refusal(
        "danger",
        "The test email could not be created",
        "Try again. If it keeps happening, check the API logs.",
      );
  }
}

function refusal(tone: "danger" | "attention", title: string, body: string): TestEmailResult {
  return { ok: false, fieldErrors: {}, notice: { tone, title, body } };
}

/** Pydantic's messages start with "Value error, "; the rest is written for people. */
function apiFieldMessage(message: string): string {
  const text = message.replace(/^Value error, /, "");
  return text.charAt(0).toUpperCase() + text.slice(1);
}
