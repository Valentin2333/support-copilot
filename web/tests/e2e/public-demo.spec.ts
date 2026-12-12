import { randomUUID } from "node:crypto";
import { expect, test } from "@playwright/test";
import { createN8nTicket, EMAILS, getTicket, openTicket, waitUntilProcessed } from "./support";

/**
 * The public demo as the API enforces it (ADR 0009, DESIGN D-49). Runs only against a stack
 * started with DEMO_MODE=true for both the API and the dashboard, and E2E_DEMO=true for the
 * tests (web/README.md "End-to-end tests"). The rest of the suite expects demo mode off: it
 * sends replies through the outbox.
 */
const RESET = /\d{2}:\d{2} UTC/;

test.describe("public demo (D-49)", () => {
  test.skip(process.env.E2E_DEMO !== "true", "needs the stack started with DEMO_MODE=true");

  test("the banner says replies are never emailed and when the demo resets", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/inbox");
    const banner = page.getByTestId("demo-banner");
    await expect(banner).toHaveAttribute("data-tone", "neutral");
    await expect(banner).toContainText(
      /Public demo with sample data\. Replies are never emailed, and all tickets reset every day at \d{2}:\d{2} UTC\. Anyone with the password shown on the sign-in page can make changes\./,
    );
    await page.setViewportSize({ width: 375, height: 800 });
    await expect(banner.locator("p:visible")).toHaveText(
      /^Public demo: no emails, resets daily at \d{2}:\d{2} UTC\.$/,
    );
  });

  test("an email ticket is approved, and the demo does not email it", async ({ page }) => {
    const { id } = await createN8nTicket(EMAILS.unknownOrder, "demo");
    expect((await waitUntilProcessed(id)).status).toBe("awaiting_approval");
    await openTicket(page, id);

    // Demo approvals never say "send" (14.7).
    const bar = page.getByTestId("decision-bar");
    await expect(bar.getByRole("button", { name: /send/i })).toHaveCount(0);
    await expect(page.getByTestId("decision-bar-helper")).toHaveText(
      "Demo: the reply will not be emailed.",
    );
    await expect(page.getByTestId("delivery")).toContainText(
      "Demo: replies are never emailed, even after approval.",
    );

    // The keyboard path asks first; its dialog says nothing is emailed.
    await page.keyboard.press("a");
    const dialog = page.getByTestId("quick-approve-dialog");
    await expect(dialog.getByRole("heading", { name: "Approve this reply?" })).toBeVisible();
    await expect(dialog).toContainText("Demo: nothing is emailed.");
    await dialog.getByRole("button", { name: "Approve", exact: true }).click();

    await expect(page.getByTestId("toast").first()).toContainText(
      "Approved. Not emailed: this public demo never sends replies.",
    );
    const delivery = page.getByTestId("delivery");
    await expect(delivery).toContainText("Not emailed: this public demo never sends replies.");
    await expect(delivery.getByRole("button")).toHaveCount(0);
    const stored = await getTicket(id);
    expect(stored.reply_status).toBe("none");
    expect(stored.status).toBe("approved");
  });

  test("an unknown ticket link mentions the daily reset", async ({ page }) => {
    await page.goto(`/tickets/${randomUUID()}`);
    const notFound = page.getByTestId("ticket-not-found");
    await expect(notFound).toContainText("There is no ticket with this id.");
    await expect(notFound).toContainText(
      new RegExp(`The public demo resets every day at ${RESET.source}, so older ticket links`),
    );
  });

  test("the sign-in page shows the demo password", async ({ browser }) => {
    const context = await browser.newContext({ storageState: { cookies: [], origins: [] } });
    const page = await context.newPage();
    await page.goto("/sign-in");
    await expect(page.getByText("Demo access: use any name and the password")).toBeVisible();
    await context.close();
  });
});
