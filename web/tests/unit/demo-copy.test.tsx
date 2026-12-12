import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import TicketNotFound from "@/app/(app)/(queue)/tickets/[id]/not-found";
import { DemoBanner } from "@/components/shell/demo-banner";

// D-48: the UI states only what is true today (no reset schedule, no "no emails" claim).
describe("demo and not-found copy (D-48)", () => {
  it("the demo banner has the short and the full sentence, and no reset or email claim", () => {
    const html = renderToStaticMarkup(<DemoBanner />);
    expect(html).toContain("Public demo with sample data.");
    expect(html).toContain(
      "Public demo with sample data. Anyone with the demo password, shown on the sign-in page, can make changes.",
    );
    expect(html).not.toMatch(/reset|emails? (are|is) sent|no emails?/i);
  });

  it("ticket not found points back to the inbox without blaming a reset", () => {
    const html = renderToStaticMarkup(<TicketNotFound />);
    expect(html).toContain("Ticket not found");
    expect(html).toContain(
      "There is no ticket with this id. Check the link, or go back to the inbox.",
    );
    expect(html).toContain("Back to inbox");
    expect(html).not.toMatch(/reset/i);
  });

  it("no shipped UI source mentions a demo reset or 'no emails are sent'", () => {
    for (const file of [
      "app/(app)/layout.tsx",
      "app/(app)/(queue)/tickets/[id]/not-found.tsx",
      "lib/action-result.ts",
      "components/shell/demo-banner.tsx",
    ]) {
      const source = readFileSync(file, "utf8");
      expect(source, file).not.toMatch(/demo reset|resets every|no emails are sent/i);
    }
  });
});
