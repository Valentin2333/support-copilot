import { describe, expect, it } from "vitest";
import { replyPresentation } from "@/lib/reply-heading";

const base = {
  decided_by: "Dana Reviewer",
  draft_reply: "AI draft text",
  final_reply: "Final text",
};

describe("replyPresentation (DESIGN 16.5, D-32)", () => {
  it("awaiting approval shows the AI draft", () => {
    const view = replyPresentation({
      ...base,
      status: "awaiting_approval",
      decision_action: null,
      final_reply: null,
    });
    expect(view).toMatchObject({ title: "AI draft", aiGenerated: true, helper: null });
    expect(view.text).toBe("AI draft text");
  });

  it("approved as drafted", () => {
    const view = replyPresentation({
      ...base,
      status: "approved",
      decision_action: "approve",
      final_reply: "AI draft text",
    });
    expect(view.title).toBe("Final reply");
    expect(view.helper).toBe("Approved as drafted.");
    expect(view.disclosure).toBeNull();
  });

  it("edited names the editor and keeps the original draft behind a disclosure", () => {
    const view = replyPresentation({ ...base, status: "approved", decision_action: "edit" });
    expect(view.title).toBe("Final reply (edited)");
    expect(view.helper).toBe("Edited by Dana Reviewer before sending.");
    expect(view.text).toBe("Final text");
    expect(view.disclosure).toEqual({ label: "Show original AI draft", text: "AI draft text" });
    expect(view.aiGenerated).toBe(false);
  });

  it("auto-approved is never called edited, even when the reply differs from the draft", () => {
    const view = replyPresentation({
      ...base,
      status: "auto_approved",
      decision_action: "auto",
      decided_by: "policy gate",
    });
    expect(view.title).toBe("Final reply");
    expect(view.title).not.toContain("edited");
    expect(view.helper).toContain("Composed automatically from verified order or FAQ facts");
    expect(view.disclosure?.label).toBe("Show AI draft");
  });

  it("auto-approved without a draft has no disclosure", () => {
    const view = replyPresentation({
      ...base,
      status: "auto_approved",
      decision_action: "auto",
      draft_reply: null,
    });
    expect(view.disclosure).toBeNull();
  });

  it("a rejected ticket never shows 'Final reply'", () => {
    const view = replyPresentation({
      ...base,
      status: "rejected",
      decision_action: "reject",
      final_reply: null,
    });
    expect(view.title).toBe("Rejected draft");
    expect(view.helper).toBe("Not sent.");
    expect(view.text).toBe("AI draft text");
  });

  it("a failed ticket with a draft says it was not sent", () => {
    const view = replyPresentation({
      ...base,
      status: "failed",
      decision_action: null,
      final_reply: null,
    });
    expect(view.title).toBe("AI draft (not sent)");
  });
});
