import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import {
  type DeliveryFacts,
  DeliverySection,
  isStuck,
  notEmailedText,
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

function render(facts: Partial<DeliveryFacts>, demoMode = false) {
  return renderToStaticMarkup(
    <DeliverySection
      facts={{ ...base, ...facts }}
      now={NOW}
      onRetry={() => {}}
      retrying={false}
      demoMode={demoMode}
    />,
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

// D-49: the API records an approved email reply it did not send (demo mode) as reply_status
// "none" with the reason in reply_error.
describe("not emailed (16.2, D-49)", () => {
  const demoNotSent = {
    status: "approved" as const,
    reply_status: "none" as const,
    reply_error: "not emailed: the API runs in demo mode (DEMO_MODE), which sends no replies",
  };

  it("demo mode: neutral Not emailed with the demo sentence and no retry", () => {
    const html = render(demoNotSent, true);
    expect(html).toContain("Not emailed");
    expect(html).toContain("Not emailed: this public demo never sends replies.");
    expect(html).not.toContain("Retry sending");
    expect(html).not.toContain("the API runs in demo mode");
  });

  it("auto-approved too", () => {
    expect(render({ ...demoNotSent, status: "auto_approved" }, true)).toContain(
      "this public demo never sends replies.",
    );
  });

  it("outside demo mode: the API's reason, without a doubled prefix, and no retry", () => {
    const html = render(demoNotSent, false);
    expect(html).toContain(
      "Not emailed: the API runs in demo mode (DEMO_MODE), which sends no replies.",
    );
    expect(html).not.toMatch(/Not emailed: not emailed/i);
    expect(html).not.toContain("Retry sending");
  });

  it("awaiting approval in demo mode says the demo never emails", () => {
    const facts = { status: "awaiting_approval" as const, reply_status: "none" as const };
    expect(render(facts, true)).toContain("Demo: replies are never emailed, even after approval.");
    expect(render(facts, false)).toContain("Nothing is sent until a person approves the draft.");
  });

  it("test, rejected and failed tickets keep their copy in demo mode", () => {
    expect(render({ source: "test_form" }, true)).toContain(
      "Test ticket: replies are never emailed.",
    );
    expect(render({ status: "rejected" }, true)).toContain("No reply was sent.");
    expect(render({ status: "failed" }, true)).toContain("Nothing was sent: processing failed.");
  });
});

describe("Not emailed text outside demo mode (D-50)", () => {
  it("strips the API's leading 'not emailed:' and the whitespace after it, any case", () => {
    expect(notEmailedText("not emailed: the mailbox is closed")).toBe(
      "Not emailed: the mailbox is closed.",
    );
    expect(notEmailedText("NOT EMAILED:   the mailbox is closed.")).toBe(
      "Not emailed: the mailbox is closed.",
    );
    expect(notEmailedText("the mailbox is closed")).toBe("Not emailed: the mailbox is closed.");
  });

  it("nothing left: just 'Not emailed.'", () => {
    expect(notEmailedText("not emailed:")).toBe("Not emailed.");
    expect(notEmailedText("Not emailed:   ")).toBe("Not emailed.");
    expect(notEmailedText("")).toBe("Not emailed.");
    expect(render({ status: "approved", reply_error: "not emailed: " }, false)).toContain(
      "Not emailed.",
    );
  });
});
