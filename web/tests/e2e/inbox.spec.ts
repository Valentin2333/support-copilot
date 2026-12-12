import { expect, test } from "@playwright/test";
import { createTestFormTicket, EMAILS, waitUntilProcessed } from "./support";

test.describe("inbox", () => {
  test("views, category and search filters live in the URL", async ({ page }) => {
    const { subject } = await createTestFormTicket(EMAILS.unknownOrder, "filter");
    await page.goto("/inbox");
    await expect(page.getByRole("heading", { level: 1, name: "Inbox" })).toBeVisible();
    const views = page.getByRole("navigation", { name: "Queue views" });
    await expect(views.getByRole("link", { name: "Needs approval" })).toHaveAttribute(
      "aria-current",
      "page",
    );

    await views.getByRole("link", { name: "All" }).click();
    await expect(page).toHaveURL(/view=all/);
    await expect(views.getByRole("link", { name: "All" })).toHaveAttribute("aria-current", "page");

    // Search by the unique subject: only that ticket is left.
    const search = page.getByRole("searchbox", { name: "Search subject or email" });
    await search.fill(subject.slice(-14, -1));
    await expect(page).toHaveURL(/q=/);
    const list = page.getByRole("list", { name: "All tickets" });
    await expect(list.getByRole("link")).toHaveCount(1);
    await expect(list.getByRole("link").first()).toContainText(subject);
    await expect(page.getByText(/Showing 1 ticket/)).toBeVisible();

    // A search that matches nothing says so and offers to clear the filters.
    await search.fill("no ticket has this text 7f3a9");
    await expect(page.getByText(/No tickets match/)).toBeVisible();
    await page.getByRole("button", { name: "Clear filters" }).first().click();
    await expect(page).not.toHaveURL(/q=/);

    // Category filter.
    await page.getByRole("combobox", { name: "Category" }).selectOption("refund");
    await expect(page).toHaveURL(/category=refund/);
    await expect(list.getByRole("link").first()).toBeVisible();
  });

  test("j and k move through the queue; / focuses search", async ({ page }) => {
    await page.goto("/inbox?view=all");
    const list = page.getByRole("list", { name: "All tickets" });
    const rows = list.getByRole("link");
    await expect(rows.nth(2)).toBeVisible();
    const first = await rows.nth(0).getAttribute("href");
    const second = await rows.nth(1).getAttribute("href");

    await page.locator("body").click({ position: { x: 5, y: 5 } });
    await page.keyboard.press("j");
    await expect(page).toHaveURL(new RegExp(`${first?.split("?")[0]}`));
    await expect(page.locator("#ticket-subject")).toBeVisible();
    await page.keyboard.press("j");
    await expect(page).toHaveURL(new RegExp(`${second?.split("?")[0]}`));
    await page.keyboard.press("k");
    await expect(page).toHaveURL(new RegExp(`${first?.split("?")[0]}`));

    await page.keyboard.press("/");
    await expect(page.getByRole("searchbox", { name: "Search subject or email" })).toBeFocused();
  });

  test("opening a ticket shows the email as plain text and its analysis", async ({ page }) => {
    const { id, subject } = await createTestFormTicket(
      {
        ...EMAILS.unknownOrder,
        text: "Hi <b>there</b>, where is order #9999?\n<script>alert(1)</script>",
      },
      "open",
    );
    await waitUntilProcessed(id);
    await page.goto(`/inbox?view=all&q=${encodeURIComponent(subject.slice(-9, -1))}`);
    await page.getByRole("link", { name: new RegExp(subject.slice(-9, -1)) }).click();
    await expect(page).toHaveURL(new RegExp(`/tickets/${id}`));
    await expect(page.locator("#ticket-subject")).toHaveText(subject);
    // Customer text is shown as text, never as HTML.
    const email = page.getByTestId("customer-email");
    await expect(email).toContainText("Hi <b>there</b>, where is order #9999?");
    await expect(email).toContainText("<script>alert(1)</script>");
    await expect(email.locator("b, script")).toHaveCount(0);
    await expect(
      page.getByText("Test ticket. Replies to test tickets are never emailed.").first(),
    ).toBeVisible();
    await expect(page.getByTestId("approval-slip")).toBeVisible();
  });
});
