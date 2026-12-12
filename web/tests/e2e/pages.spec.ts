import { expect, test } from "@playwright/test";
import { getSummary } from "./support";

test.describe("stats and reports", () => {
  test("stats: KPI strips, charts with table views, window switch", async ({ page }) => {
    await page.goto("/stats");
    await expect(page.getByRole("heading", { level: 1, name: "Stats" })).toBeVisible();
    await expect(
      page.getByRole("region", { name: "Tickets and decisions · last 7 days" }),
    ).toBeVisible();
    await expect(
      page.getByRole("region", { name: "AI cost and reliability · last 7 days" }),
    ).toBeVisible();

    // "Now" is the live count, the same as the Inbox badge (D-31).
    const live = (await getSummary()).by_status.awaiting_approval ?? 0;
    const needsApproval = page.getByTestId("kpi-needs-approval");
    await expect(needsApproval).toContainText("Needs approval now");
    await expect(needsApproval.locator("dd").first()).toHaveText(live.toLocaleString("en-GB"));
    await expect(needsApproval).toContainText(/of them received in the last 7 days/);
    await expect(page.getByRole("heading", { name: "Tickets per day" })).toBeVisible();

    const panel = page.getByRole("region", { name: "Tickets per day" });
    await panel.getByRole("button", { name: "Table" }).click();
    await expect(panel.getByRole("button", { name: "Table" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await expect(panel.getByRole("table", { name: "Tickets per day" })).toBeVisible();

    const window = page.getByRole("navigation", { name: "Time window" });
    await window.getByRole("link", { name: "30 days" }).click();
    await expect(page).toHaveURL(/days=30/);
    await expect(window.getByRole("link", { name: "30 days" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    await expect(page.getByText(/Last 30 days, UTC/)).toBeVisible();

    // Models table sorts by cost.
    const models = page.getByRole("table", { name: "LLM calls by model" });
    await models.getByRole("button", { name: /Cost \(USD\)/ }).click();
    await expect(models.getByRole("columnheader", { name: /Cost \(USD\)/ })).toHaveAttribute(
      "aria-sort",
      "descending",
    );
  });

  test("reports: list, a week, and a week that is not a Monday", async ({ page }) => {
    await page.goto("/reports");
    await expect(page.getByRole("heading", { level: 1, name: "Weekly reports" })).toBeVisible();
    const table = page.getByRole("table", { name: "Weekly reports" });
    await table.getByRole("link").first().click();
    await expect(page).toHaveURL(/\/reports\/\d{4}-\d{2}-\d{2}$/);
    await expect(page.getByRole("heading", { level: 1, name: /^Week of / })).toBeVisible();
    await expect(page.getByRole("button", { name: "Download markdown" })).toBeVisible();

    const download = page.waitForEvent("download");
    await page.getByRole("button", { name: "Download markdown" }).click();
    expect((await download).suggestedFilename()).toMatch(
      /^support-copilot-week-\d{4}-\d{2}-\d{2}\.md$/,
    );

    await page.goto("/reports/2026-12-09");
    await expect(page.getByText("Weekly reports start on a Monday. Try 7 Dec 2026.")).toBeVisible();
    await page.goto("/reports/2020-01-06");
    await expect(page.getByText("There is no report for the week of 6 Jan 2020.")).toBeVisible();
  });

  test("unknown pages and tickets", async ({ page }) => {
    const missing = "/tickets/00000000-0000-4000-8000-000000000000";
    await page.goto(missing);
    await expect(page.getByText("There is no ticket with this id.")).toBeVisible();
    // D-30: rendered in place, so the title must say what the page shows.
    await expect(page).toHaveTitle("Ticket not found · Support Copilot");

    // After a client navigation (here: Back from the inbox), focus lands on the h1.
    await page.waitForLoadState("networkidle");
    await page.getByRole("link", { name: "Back to inbox" }).click();
    await expect(page).toHaveURL(/\/inbox/);
    await page.goBack();
    await expect(page).toHaveURL(new RegExp(missing));
    await expect(page.getByRole("heading", { level: 1, name: "Ticket not found" })).toBeFocused();
    await page.goto("/no-such-page");
    await expect(page.getByText("This page doesn't exist.")).toBeVisible();
  });
});
