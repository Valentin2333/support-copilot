import { expect, test } from "@playwright/test";

/**
 * A misconfigured deployment (D-49, fail closed): the dashboard runs with DEMO_MODE=true but the
 * API does not confirm demo mode. Runs only with E2E_DEMO_MISMATCH=true against such a stack.
 */
test.describe("dashboard demo flag without an API in demo mode", () => {
  test.skip(process.env.E2E_DEMO_MISMATCH !== "true", "needs web DEMO_MODE=true, API off");

  test("the sign-in page shows no demo password", async ({ browser }) => {
    const context = await browser.newContext({ storageState: { cookies: [], origins: [] } });
    const page = await context.newPage();
    await page.goto("/sign-in");
    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
    await expect(page.getByText(/Demo access/)).toHaveCount(0);
    await context.close();
  });

  test("the banner claims no email or reset safeguard", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/inbox");
    const banner = page.getByTestId("demo-banner");
    await expect(banner.locator("p:visible")).toHaveText(
      "Public demo with sample data. Anyone with the demo password, shown on the sign-in page, can make changes.",
    );
    await expect(banner).not.toContainText(/emailed|reset/);
  });
});
