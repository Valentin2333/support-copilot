import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import {
  type DeliveryFacts,
  DeliverySection,
  isStuck,
  STUCK_AFTER_MS,
} from "@/components/ticket/delivery";

// Demo and test tickets are never emailed, so the seeded data has no reply delivery states.
// These render the delivery section for each state the API can report.
const NOW = Date.parse("2026-12-12T12:00:00Z");
const base: DeliveryFacts = {
  source: "n8n",
  status: "approved",
  reply_status: "none",
  reply_claimed_at: null,
  reply_sent_at: null,
  reply_error: null,
};

function render(facts: Partial<DeliveryFacts>) {
  return renderToStaticMarkup(
    <DeliverySection facts={{ ...base, ...facts }} now={NOW} onRetry={() => {}} retrying={false} />,
  );
}

describe("reply delivery states", () => {
  it("test tickets are never emailed", () => {
    expect(render({ source: "test_form" })).toContain("Test ticket: replies are never emailed.");
  });

  it("queued", () => {
    const html = render({ reply_status: "pending" });
    expect(html).toContain("Queued");
    expect(html).not.toContain("Retry sending");
  });

  it("sending, recently: no retry yet", () => {
    const html = render({
      reply_status: "sending",
      reply_claimed_at: new Date(NOW - 60_000).toISOString(),
    });
    expect(html).toContain("Sending since");
    expect(html).toContain("Retry is possible 15 minutes after sending started");
    expect(html).not.toContain("Retry sending");
  });

  it("sending for too long: stuck, retry asks first", () => {
    const claimed = new Date(NOW - STUCK_AFTER_MS - 60_000).toISOString();
    const facts = { ...base, reply_status: "sending" as const, reply_claimed_at: claimed };
    expect(isStuck(facts, NOW)).toBe(true);
    const html = render(facts);
    expect(html).toContain("Sending has not finished for 16 min.");
    expect(html).toContain("Retry sending…");
  });

  it("sent", () => {
    const html = render({ reply_status: "sent", reply_sent_at: "2026-12-12T11:00:00Z" });
    expect(html).toContain("Sent");
    expect(html).toContain('dateTime="2026-12-12T11:00:00Z"');
  });

  it("failed: shows the error as text and a direct retry", () => {
    const html = render({
      reply_status: "failed",
      reply_error: "<b>SMTP 550</b> mailbox unavailable",
    });
    expect(html).toContain("The reply could not be sent. Nothing reached the customer.");
    expect(html).toContain("&lt;b&gt;SMTP 550&lt;/b&gt;");
    expect(html).toContain("Retry sending</button>");
  });

  it("records who retried", () => {
    const html = render({
      reply_status: "pending",
      reply_retried_by: "Dana",
      reply_retried_at: "2026-12-12T11:30:00Z",
    });
    expect(html).toContain("Retried by Dana");
  });
});
