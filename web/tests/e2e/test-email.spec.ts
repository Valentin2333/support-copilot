import { expect, test } from "@playwright/test";
import { getTicket } from "./support";

test.describe("test email", () => {
  test("no blur errors before the first submit; one submit checks every field (D-37)", async ({
    page,
  }) => {
    await page.goto("/test-email");
    await page.waitForLoadState("networkidle");
    const email = page.getByLabel("Customer email");
    await email.fill("not-an-email");
    await email.blur();
    // Nothing moves under the pointer before the first submit.
    await expect(email).not.toHaveAttribute("aria-invalid", "true");
    await expect(page.locator("#test-email-from_email-error")).toHaveCount(0);

    // A single click submits and reports both problems at once.
    await page.getByRole("button", { name: "Create test ticket" }).click();
    const summary = page.getByTestId("error-summary");
    await expect(summary).toBeFocused();
    await expect(summary.getByRole("link")).toHaveCount(2);
    await expect(summary).toContainText("Enter an email address like name@example.com.");
    await expect(page.getByLabel(/^Message/)).toHaveAttribute("aria-invalid", "true");

    // After the first submit, a fixed field clears as soon as it is valid.
    await email.fill("jane@example.com");
    await expect(email).not.toHaveAttribute("aria-invalid", "true");
    await expect(summary.getByRole("link")).toHaveCount(1);
  });

  test("validates, fills an example and creates a test ticket", async ({ page }) => {
    await page.goto("/test-email");
    await expect(page.getByRole("heading", { level: 1, name: "Send a test email" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Nothing is emailed" })).toBeVisible();
    // Hydrated: a submit before React attaches would be a plain form post.
    await page.waitForLoadState("networkidle");

    // Two errors: a summary that takes focus and links to the fields.
    await page.getByRole("button", { name: "Create test ticket" }).click();
    const summary = page.getByTestId("error-summary");
    await expect(summary).toBeFocused();
    await expect(summary.getByRole("link")).toHaveCount(2);
    await expect(page.getByLabel("Customer email")).toHaveAttribute("aria-invalid", "true");

    // A format error on blur.
    await page.getByLabel("Customer email").fill("Jane <jane@example.com>");
    await page.getByLabel("Customer email").blur();
    await expect(page.locator("#test-email-from_email-error")).toHaveText(
      "Enter an email address like name@example.com.",
    );

    // Typed text is protected when an example would replace it.
    await page.getByRole("button", { name: "Refund for a damaged item" }).click();
    const replace = page.getByTestId("replace-dialog");
    await expect(replace).toBeVisible();
    await replace.getByRole("button", { name: "Replace text" }).click();
    await expect(page.getByLabel("Customer email")).toHaveValue("aoife.byrne@example.com");
    await expect(page.getByLabel(/^Message/)).toHaveValue(/order #1047/);

    const subject = `Chipped mug in my order #1047 [e2e form ${Date.now()}]`;
    await page.getByLabel("Subject (optional)").fill(subject);
    await page.getByRole("button", { name: "Create test ticket" }).click();
    await expect(page).toHaveURL(/\/tickets\/[0-9a-f-]{36}$/);
    await expect(page.getByTestId("toast").first()).toContainText("Test ticket created.");
    await expect(page.locator("#ticket-subject")).toHaveText(subject);

    const id = page.url().split("/").at(-1) ?? "";
    const ticket = await getTicket(id);
    expect(ticket.source).toBe("test_form");
    expect(ticket.customer_email).toBe("aoife.byrne@example.com");
  });
});
