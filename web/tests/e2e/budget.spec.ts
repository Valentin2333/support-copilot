import { expect, test } from "@playwright/test";

/**
 * The daily LLM budget, reached (DESIGN 20.3, 21.4, D-49). Read-only: it creates no ticket. Runs
 * only against an API started with LLM_MOCK=false and LLM_DAILY_BUDGET_USD=0 (no real call is
 * ever made: the budget refuses every one; use a dummy OPENROUTER_API_KEY), with E2E_BUDGET=true
 * for the tests. In mock mode the budget never applies and none of this is shown.
 */
test.describe("daily LLM budget reached (D-49)", () => {
  test.skip(process.env.E2E_BUDGET !== "true", "needs an API with LLM_DAILY_BUDGET_USD=0");

  test("the queue shows one compact attention line", async ({ page }) => {
    await page.goto("/inbox");
    const notice = page.getByTestId("budget-notice");
    await expect(notice).toContainText(
      /^Daily AI budget used up until \d{2}:\d{2}\u00a0UTC\. New tickets fail until then; failed tickets can be reprocessed after that\.$/,
    );
    // Above the failed-replies notice, at the top of the queue.
    const box = await notice.boundingBox();
    const delivery = page.getByTestId("delivery-notice");
    if (await delivery.count()) {
      expect(box?.y ?? 0).toBeLessThan((await delivery.boundingBox())?.y ?? 0);
    }
  });

  test("the test email page warns, and the form stays usable", async ({ page }) => {
    await page.goto("/test-email");
    await expect(page.getByRole("heading", { name: "Daily AI budget reached" })).toBeVisible();
    await expect(page.getByText(/A test ticket created now fails without a draft\./)).toBeVisible();
    await expect(page.getByRole("button", { name: "Create test ticket" })).toBeEnabled();
  });

  test("Stats shows today's spend against the budget", async ({ page }) => {
    await page.goto("/stats?days=90");
    await expect(page.getByTestId("today-spend")).toContainText(
      /^Budget reached\. Today’s LLM spend: \$[\d.]+ of the \$0\.00 daily budget\. Resets at \d{2}:\d{2} UTC\./,
    );
  });
});
