import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { DemoBanner } from "@/components/shell/demo-banner";
import { TicketNotFoundView } from "@/components/ticket/ticket-not-found";
import {
  approvedToast,
  bannerCopy,
  decisionBarCopy,
  demoFacts,
  demoPasswordToShow,
  moneyConfirmLabel,
  notFoundResetSentence,
  quickApproveCopy,
  sendMode,
  utcClock,
} from "@/lib/demo-copy";
import { dashboardConfig } from "@/lib/schemas";
import fixture from "../fixtures/dashboard-config.json";

// D-49: demo copy follows what the API reports in GET /dashboard/config; D-51's warning when it
// does not confirm demo mode or cannot be read.
const base = dashboardConfig.parse(fixture);
const demoOn = { ...base, demo_mode: true, demo_reset_at: "2026-12-13T03:00:00Z" };
const demoNoReset = { ...base, demo_mode: true, demo_reset_at: null };

describe("utcClock", () => {
  it("formats the UTC time of day, 24-hour", () => {
    expect(utcClock("2026-12-13T03:00:00Z")).toBe("03:00");
    expect(utcClock("2026-12-13T05:30:00+02:00")).toBe("03:30");
    expect(utcClock("2026-12-13T23:05:00Z")).toBe("23:05");
  });

  it("is null for a missing or unreadable time", () => {
    expect(utcClock(null)).toBeNull();
    expect(utcClock(undefined)).toBeNull();
    expect(utcClock("not a date")).toBeNull();
  });
});

describe("demo banner copy (12.1, D-49)", () => {
  it("demo mode with a reset time: no emails and the reset, from the API's time", () => {
    const copy = bannerCopy(demoFacts(demoOn));
    expect(copy.full).toBe(
      "Public demo with sample data. Replies are never emailed, and all tickets reset every day at 03:00 UTC. Anyone with the password shown on the sign-in page can make changes.",
    );
    expect(copy.short).toBe("Public demo: no emails, resets daily at 03:00 UTC.");
    const other = bannerCopy(demoFacts({ ...demoOn, demo_reset_at: "2026-12-13T07:00:00Z" }));
    expect(other.short).toContain("07:00 UTC");
  });

  it("demo mode without a reset time: no reset clause", () => {
    const copy = bannerCopy(demoFacts(demoNoReset));
    expect(copy.full).toBe(
      "Public demo with sample data. Replies are never emailed. Anyone with the password shown on the sign-in page can make changes.",
    );
    expect(copy.short).toBe("Public demo: replies are never emailed.");
  });

  it("API not in demo mode, or config unreadable: an attention warning that replies may be emailed (D-51)", () => {
    for (const config of [base, null]) {
      const copy = bannerCopy(demoFacts(config));
      expect(copy.tone).toBe("attention");
      expect(copy.short).toBe("Demo not confirmed: replies may be emailed.");
      expect(copy.full).toBe(
        "Demo mode is not confirmed by the API, so approved replies to email tickets may be sent to customers.",
      );
      expect(`${copy.short} ${copy.full}`).not.toMatch(/sample data|reset|password/i);
    }
    expect(bannerCopy(demoFacts(demoOn)).tone).toBe("neutral");
    expect(bannerCopy(demoFacts(demoNoReset)).tone).toBe("neutral");
  });

  it("the warning banner has the attention tone and a hidden Warning icon", () => {
    const html = renderToStaticMarkup(<DemoBanner copy={bannerCopy(demoFacts(null))} />);
    expect(html).toContain('data-tone="attention"');
    expect(html).toContain("bg-attention-bg");
    expect(html).toMatch(/<svg[^>]*aria-hidden="true"[^>]*class="[^"]*text-attention-icon/);
    expect(html).toContain("Demo not confirmed: replies may be emailed.");
    const neutral = renderToStaticMarkup(<DemoBanner copy={bannerCopy(demoFacts(demoOn))} />);
    expect(neutral).toContain("bg-neutral-bg");
    expect(neutral).not.toContain("<svg");
  });

  it("the banner renders both widths' copy", () => {
    const html = renderToStaticMarkup(<DemoBanner copy={bannerCopy(demoFacts(demoOn))} />);
    expect(html).toContain("Public demo: no emails, resets daily at 03:00 UTC.");
    expect(html).toContain("Replies are never emailed, and all tickets reset every day");
  });
});

describe("demo password on the sign-in page (fail closed)", () => {
  it("only when the web flag and the API both say demo mode", () => {
    expect(demoPasswordToShow(true, demoOn, "demo-password-1")).toBe("demo-password-1");
  });

  it("web DEMO_MODE on but the API not in demo mode: no password", () => {
    expect(demoPasswordToShow(true, base, "demo-password-1")).toBeNull();
  });

  it("API in demo mode but the web flag off: no password", () => {
    expect(demoPasswordToShow(false, demoOn, "demo-password-1")).toBeNull();
  });

  it("config unreadable: no password", () => {
    expect(demoPasswordToShow(true, null, "demo-password-1")).toBeNull();
  });

  it("no password configured: nothing to show", () => {
    expect(demoPasswordToShow(true, demoOn, null)).toBeNull();
    expect(demoPasswordToShow(true, demoOn, "")).toBeNull();
  });
});

describe("ticket not found (20.3)", () => {
  it("adds the reset sentence only in demo mode with a reset time", () => {
    expect(notFoundResetSentence(demoFacts(demoOn))).toBe(
      "The public demo resets every day at 03:00 UTC, so older ticket links stop working.",
    );
    expect(notFoundResetSentence(demoFacts(demoNoReset))).toBeNull();
    expect(notFoundResetSentence(demoFacts(base))).toBeNull();
    expect(notFoundResetSentence(demoFacts(null))).toBeNull();
  });

  it("renders the first sentence always, and no reset wording without one", () => {
    const plain = renderToStaticMarkup(<TicketNotFoundView resetSentence={null} />);
    expect(plain).toContain("Ticket not found");
    expect(plain).toContain(
      "There is no ticket with this id. Check the link, or go back to the inbox.",
    );
    expect(plain).toContain("Back to inbox");
    expect(plain).not.toMatch(/reset/i);
    const demo = renderToStaticMarkup(
      <TicketNotFoundView resetSentence={notFoundResetSentence(demoFacts(demoOn))} />,
    );
    expect(demo).toContain("go back to the inbox. The public demo resets every day at 03:00 UTC");
  });
});

describe("approve copy (14.7, 15.6, 20.4)", () => {
  it("send mode: test sources, demo email tickets and real email tickets", () => {
    expect(sendMode("test_form", false)).toBe("test");
    expect(sendMode("demo", true)).toBe("test");
    expect(sendMode("n8n", true)).toBe("demo");
    expect(sendMode("n8n", false)).toBe("email");
  });

  it("demo approvals never say send", () => {
    for (const editing of [false, true]) {
      for (const money of [false, true]) {
        const copy = decisionBarCopy("demo", { editing, money });
        expect(copy.primary, `${editing} ${money}`).not.toMatch(/send/i);
      }
    }
    expect(decisionBarCopy("demo", { editing: false, money: false })).toEqual({
      primary: "Approve",
      helper: "Demo: the reply will not be emailed.",
    });
    expect(quickApproveCopy("demo")).toEqual({
      title: "Approve this reply?",
      confirm: "Approve",
      line: "Demo: nothing is emailed.",
    });
    expect(moneyConfirmLabel("demo", false)).toBe("Approve");
    expect(moneyConfirmLabel("demo", true)).toBe("Save edited reply");
  });

  it("outside demo mode the copy is unchanged", () => {
    expect(decisionBarCopy("email", { editing: false, money: false }).primary).toBe(
      "Approve and send",
    );
    expect(decisionBarCopy("email", { editing: true, money: false }).primary).toBe(
      "Send edited reply",
    );
    expect(decisionBarCopy("email", { editing: true, money: true }).primary).toBe(
      "Review and send…",
    );
    expect(decisionBarCopy("test", { editing: false, money: false }).helper).toBe(
      "Test ticket: the reply will not be emailed.",
    );
    expect(decisionBarCopy("email", { editing: false, money: true }).primary).toBe(
      "Review and approve…",
    );
    expect(quickApproveCopy("email").title).toBe("Approve and send this reply?");
    expect(quickApproveCopy("test").line).toBe("Test ticket: nothing is emailed.");
    expect(moneyConfirmLabel("email", false)).toBe("Approve and send");
    expect(moneyConfirmLabel("test", false)).toBe("Approve");
    expect(moneyConfirmLabel("email", true)).toBe("Send edited reply");
  });

  it("the approve toast follows the returned reply_status", () => {
    expect(approvedToast({ source: "n8n", replyStatus: "pending", demoMode: false })).toBe(
      "Approved. The reply is queued for sending.",
    );
    expect(approvedToast({ source: "n8n", replyStatus: "none", demoMode: true })).toBe(
      "Approved. Not emailed: this public demo never sends replies.",
    );
    // Demo mode reported, but the API queued it anyway: the toast says what happened.
    expect(approvedToast({ source: "n8n", replyStatus: "pending", demoMode: true })).toBe(
      "Approved. The reply is queued for sending.",
    );
    expect(approvedToast({ source: "n8n", replyStatus: "none", demoMode: false })).toBe(
      "Approved. The reply was not queued for sending; see the Delivery section.",
    );
    expect(approvedToast({ source: "test_form", replyStatus: "none", demoMode: true })).toBe(
      "Approved. Test ticket, nothing was emailed.",
    );
  });
});

describe("dashboard config schema", () => {
  it("an older API without the milestone 9 fields reads as no demo and no budget", () => {
    const old = dashboardConfig.parse({
      auto_approve_threshold: 0.85,
      llm_mock: true,
      test_form_max_per_hour: 5,
      test_form_max_per_day: 20,
    });
    expect(old.demo_mode).toBe(false);
    expect(old.demo_reset_at).toBeNull();
    expect(old.llm_budget).toBeNull();
  });

  it("reads the API's fields with their nullability", () => {
    const parsed = dashboardConfig.parse({
      ...fixture,
      demo_mode: true,
      demo_reset_at: "2026-12-13T03:00:00Z",
      llm_budget: {
        daily_budget_usd: 1,
        applies: true,
        spent_today_usd: null,
        unpriced_calls_today: null,
        reached: null,
        resets_at: "2026-12-13T00:00:00Z",
      },
    });
    expect(parsed.llm_budget?.reached).toBeNull();
  });
});
