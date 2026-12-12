import type { DashboardConfig, ReplyStatus, TicketSource } from "./schemas";

/**
 * Demo copy (DESIGN 12.1, 14.7, 16.2, 20.3, 20.4; D-49 to D-51). The dashboard states that
 * replies are never emailed, or that the demo resets, only when the API says it enforces it
 * (`GET /dashboard/config`): the web server's DEMO_MODE alone shows the banner and nothing more.
 * Pure functions, so every variant is unit tested.
 */

/** "03:00": the UTC time of day of an ISO timestamp, 24-hour. Null when it cannot be read. */
export function utcClock(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${pad(date.getUTCHours())}:${pad(date.getUTCMinutes())}`;
}

/** What the API reports about demo mode; `null` config means it could not be read. */
export type DemoFacts = { demoMode: boolean; resetClock: string | null };

export function demoFacts(config: DashboardConfig | null): DemoFacts {
  if (!config?.demo_mode) return { demoMode: false, resetClock: null };
  return { demoMode: true, resetClock: utcClock(config.demo_reset_at) };
}

/** `attention`: the API does not confirm demo mode, so approvals may email customers (D-51). */
export type BannerCopy = { tone: "neutral" | "attention"; short: string; full: string };

/** The demo banner (12.1). Only shown when the web server runs with DEMO_MODE=true. */
export function bannerCopy(facts: DemoFacts): BannerCopy {
  const password = "Anyone with the password shown on the sign-in page can make changes.";
  if (facts.demoMode && facts.resetClock) {
    return {
      tone: "neutral",
      short: `Public demo: no emails, resets daily at ${facts.resetClock} UTC.`,
      full: `Public demo with sample data. Replies are never emailed, and all tickets reset every day at ${facts.resetClock} UTC. ${password}`,
    };
  }
  if (facts.demoMode) {
    return {
      tone: "neutral",
      short: "Public demo: replies are never emailed.",
      full: `Public demo with sample data. Replies are never emailed. ${password}`,
    };
  }
  // D-51: the API does not confirm demo mode (or cannot be read), so nothing about sample data,
  // a reset or the password is known; what matters is that approvals may email customers.
  return {
    tone: "attention",
    short: "Demo not confirmed: replies may be emailed.",
    full: "Demo mode is not confirmed by the API, so approved replies to email tickets may be sent to customers.",
  };
}

/** The ticket not-found page's second sentence (20.3), or null when there is none. */
export function notFoundResetSentence(facts: DemoFacts): string | null {
  if (!facts.demoMode || !facts.resetClock) return null;
  return `The public demo resets every day at ${facts.resetClock} UTC, so older ticket links stop working.`;
}

/**
 * Where an approved reply goes: emailed by the outbox, never emailed because it is a test
 * ticket, or never emailed because the API runs the public demo (an n8n ticket in demo mode).
 */
export type SendMode = "email" | "test" | "demo";

export function sendMode(source: TicketSource, demoMode: boolean): SendMode {
  if (source !== "n8n") return "test";
  return demoMode ? "demo" : "email";
}

/** The decision bar's primary label and helper line (14.7). Demo approvals never say "send". */
export function decisionBarCopy(
  mode: SendMode,
  { editing, money }: { editing: boolean; money: boolean },
): { primary: string; helper: string | null } {
  if (editing) {
    if (mode === "demo")
      return { primary: money ? "Review and save…" : "Save edited reply", helper: null };
    return { primary: money ? "Review and send…" : "Send edited reply", helper: null };
  }
  if (money) return { primary: "Review and approve…", helper: null };
  if (mode === "test")
    return { primary: "Approve", helper: "Test ticket: the reply will not be emailed." };
  if (mode === "demo")
    return { primary: "Approve", helper: "Demo: the reply will not be emailed." };
  return { primary: "Approve and send", helper: null };
}

/** The quick-approve dialog (15.6, 14.7). */
export function quickApproveCopy(mode: SendMode): { title: string; confirm: string; line: string } {
  if (mode === "test")
    return {
      title: "Approve this reply?",
      confirm: "Approve",
      line: "Test ticket: nothing is emailed.",
    };
  if (mode === "demo")
    return { title: "Approve this reply?", confirm: "Approve", line: "Demo: nothing is emailed." };
  return {
    title: "Approve and send this reply?",
    confirm: "Approve and send",
    line: "The reply is queued and sent by the outbox.",
  };
}

/** The money dialog's last line about email (15.6, D-52), like the quick dialog; none for email. */
export function moneyEmailLine(mode: SendMode): string | null {
  if (mode === "email") return null;
  return quickApproveCopy(mode).line;
}

/** The money dialog's confirm button (15.6, 14.7). */
export function moneyConfirmLabel(mode: SendMode, edited: boolean): string {
  if (mode === "demo") return edited ? "Save edited reply" : "Approve";
  if (edited) return "Send edited reply";
  return mode === "test" ? "Approve" : "Approve and send";
}

/**
 * The toast after an approval (20.4). It follows the `reply_status` the API returned, never an
 * assumption: an email ticket the API did not queue says so.
 */
export function approvedToast({
  source,
  replyStatus,
  demoMode,
}: {
  source: TicketSource;
  replyStatus: ReplyStatus;
  demoMode: boolean;
}): string {
  if (source !== "n8n") return "Approved. Test ticket, nothing was emailed.";
  if (replyStatus !== "none") return "Approved. The reply is queued for sending.";
  return demoMode
    ? "Approved. Not emailed: this public demo never sends replies."
    : "Approved. The reply was not queued for sending; see the Delivery section.";
}

/**
 * The demo password on the sign-in page: only when the dashboard runs with DEMO_MODE=true
 * **and** the API confirms demo mode (it is what stops emails and resets the data). A mismatch
 * or an unreadable config shows no password: anyone holding it could otherwise approve replies
 * that a non-demo API emails to real customers.
 */
export function demoPasswordToShow(
  webDemo: boolean,
  config: Pick<DashboardConfig, "demo_mode"> | null,
  password: string | null,
): string | null {
  if (!webDemo || config?.demo_mode !== true) return null;
  return password || null;
}
