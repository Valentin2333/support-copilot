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

  test("the banner warns that replies may be emailed (D-51)", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/inbox");
    const banner = page.getByTestId("demo-banner");
    await expect(banner).toHaveAttribute("data-tone", "attention");
    await expect(banner.locator("p:visible")).toHaveText(
      "Demo mode is not confirmed by the API, so approved replies to email tickets may be sent to customers.",
    );
    await expect(banner).not.toContainText(/sample data|reset|password/);
    await page.setViewportSize({ width: 375, height: 800 });
    await expect(banner.locator("p:visible")).toHaveText(
      "Demo not confirmed: replies may be emailed.",
    );
  });
});
