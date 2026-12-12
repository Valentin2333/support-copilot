import { expect, type Page, test } from "@playwright/test";
import { createTestFormTicket, EMAILS, openTicket, runSql, waitUntilProcessed } from "./support";

/** True when the document itself can scroll (DESIGN 12.2: it must not at >= 1280 px). */
async function documentOverflow(page: Page) {
  return page.evaluate(() => {
    const root = document.scrollingElement ?? document.documentElement;
    return { scrollHeight: root.scrollHeight, innerHeight: window.innerHeight };
  });
}

async function refundTicket(tag: string) {
  const created = await createTestFormTicket(EMAILS.refund, tag);
  const ticket = await waitUntilProcessed(created.id);
  expect(ticket.order_snapshot).toBeTruthy();
  return created.id;
}

test.describe("layout at desktop widths", () => {
  for (const width of [1280, 1440]) {
    test(`the page does not scroll on a ticket with an order at ${width} px (M1)`, async ({
      page,
    }) => {
      await page.setViewportSize({ width, height: 800 });
      const id = await refundTicket(`scroll-${width}`);
      await openTicket(page, id);
      await expect(page.getByTestId("line-total").first()).toBeVisible();

      const { scrollHeight, innerHeight } = await documentOverflow(page);
      expect(scrollHeight).toBe(innerHeight);

      // A wheel turn over the sidebar leaves the shell where it is.
      await page.mouse.move(100, 400);
      await page.mouse.wheel(0, 600);
      await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0);
    });
  }

  test("line items show the line total and the unit price when more than one (D-33)", async ({
    page,
  }) => {
    const id = await refundTicket("line-total");
    await openTicket(page, id);
    const mugs = page.getByRole("row", { name: /4 × Stoneware Mug/ });
    await expect(mugs.getByTestId("line-total")).toContainText("€96.00");
    await expect(mugs.getByTestId("line-total")).toContainText("€24.00 each");
    await expect(page.getByRole("columnheader", { name: "Line total" })).toBeAttached();
  });

  for (const width of [768, 1440]) {
    test(`the inbox filters keep visible labels and values at ${width} px (M2)`, async ({
      page,
    }) => {
      await page.setViewportSize({ width, height: 900 });
      await page.goto("/inbox?view=all");
      await page.waitForLoadState("networkidle");

      const search = page.getByLabel("Search subject or email");
      await expect(page.locator('label[for="queue-search"]')).toBeVisible();
      await expect(search).toBeVisible();

      const category = page.locator("#queue-category");
      await expect(page.locator('label[for="queue-category"]')).toBeVisible();
      await expect(page.locator('label[for="queue-category"]')).toHaveText("Category");
      const box = await category.boundingBox();
      expect(box?.width ?? 0).toBeGreaterThanOrEqual(160);

      await category.selectOption("product_question");
      await expect(page).toHaveURL(/category=product_question/);
      await expect(category).toHaveValue("product_question");
    });
  }
});

test.describe("key hints (D-35)", () => {
  test("key caps show at 1440 px with a fine pointer", async ({ page }) => {
    const created = await createTestFormTicket(EMAILS.unknownOrder, "kbd-wide");
    await waitUntilProcessed(created.id);
    await openTicket(page, created.id);
    await expect(page.getByTestId("decision-bar").locator("kbd").first()).toBeVisible();
  });

  test.describe("on a touch phone", () => {
    test.use({ viewport: { width: 375, height: 812 }, hasTouch: true, isMobile: true });

    test("no key caps in the decision bar; shortcuts stay on the controls", async ({ page }) => {
      const created = await createTestFormTicket(EMAILS.unknownOrder, "kbd-touch");
      await waitUntilProcessed(created.id);
      await openTicket(page, created.id);
      const bar = page.getByTestId("decision-bar");
      await expect(bar.getByRole("button", { name: "Edit reply" })).toBeVisible();
      await expect(bar.locator("kbd")).toHaveCount(3);
      for (const kbd of await bar.locator("kbd").all()) await expect(kbd).toBeHidden();
      await expect(bar.getByRole("button", { name: "Edit reply" })).toHaveAttribute(
        "aria-keyshortcuts",
        "e",
      );
    });

    test("the orientation notice starts collapsed to its heading (D-38)", async ({ page }) => {
      await page.goto("/inbox");
      await page.waitForLoadState("networkidle");
      const toggle = page.getByRole("button", { name: "How Support Copilot works" });
      await expect(toggle).toHaveAttribute("aria-expanded", "false");
      const steps = page.locator("#orientation-compact");
      await expect(steps).toBeHidden();
      await toggle.click();
      await expect(toggle).toHaveAttribute("aria-expanded", "true");
      await expect(steps.getByText("A customer email arrives and becomes a ticket.")).toBeVisible();
      await expect(page.getByRole("button", { name: "Dismiss" })).toBeVisible();
    });
  });
});

test("a ticket still processing after two minutes says so (D-34)", async ({ page }) => {
  const created = await createTestFormTicket(EMAILS.unknownOrder, "stuck");
  await waitUntilProcessed(created.id);
  // Test setup only: put the ticket back to "received", as if the agent had stopped.
  runSql(
    `UPDATE tickets SET status = 'received', draft_reply = NULL, decision_action = NULL, created_at = now() - interval '36 minutes' WHERE id = '${created.id}' AND status = 'awaiting_approval'`,
  );
  await openTicket(page, created.id);
  await expect(page.getByText("Taking longer than usual", { exact: true })).toBeVisible();
  await expect(page.getByText(/The agent has not finished after 36 min\./)).toBeVisible();
  await expect(page.getByText("process_pending", { exact: true })).toBeVisible();
});
