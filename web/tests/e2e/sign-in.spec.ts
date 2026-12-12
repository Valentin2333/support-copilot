import { expect, test } from "@playwright/test";
import { OPERATOR, password } from "./support";

test.describe("sign-in", () => {
  test("protects every page and returns to it after signing in", async ({ page }) => {
    await page.goto("/stats?days=14");
    await expect(page).toHaveURL(/\/sign-in\?next=%2Fstats%3Fdays%3D14/);
    // No cookie at all is a first visit, not an ended session: no "session ended" notice.
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.getByText("Your session ended. Sign in again to continue.")).toHaveCount(0);

    // A wrong password: a field error, the typed name kept, focus on the password.
    await page.getByLabel("Your name").fill(OPERATOR);
    await page.getByLabel("Team password").fill("not-the-password");
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(
      page.getByText("That password is not right. Check it with your team lead."),
    ).toBeVisible();
    await expect(page.getByLabel("Team password")).toBeFocused();
    await expect(page.getByLabel("Your name")).toHaveValue(OPERATOR);

    // A name the system uses for itself is refused before any decision is made.
    await page.getByLabel("Your name").fill("P0licy Gate");
    await page.getByLabel("Team password").fill(password());
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(
      page.getByText(
        "This name is reserved for the system, so decisions under it could be mistaken for automatic ones. Use your own name.",
      ),
    ).toBeVisible();

    await page.getByLabel("Your name").fill(OPERATOR);
    await page.getByLabel("Team password").fill(password());
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page).toHaveURL(/\/stats\?days=14$/);
    await expect(page.getByRole("heading", { level: 1, name: "Stats" })).toBeVisible();

    const cookie = (await page.context().cookies()).find((item) => item.name === "sc_session");
    expect(cookie?.httpOnly).toBe(true);
    expect(cookie?.sameSite).toBe("Lax");

    // Sign out ends the session.
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page).toHaveURL(/\/sign-in\?reason=signed-out/);
    await expect(page.getByText("You signed out.")).toBeVisible();
    await page.goto("/inbox");
    await expect(page).toHaveURL(/\/sign-in/);
  });

  test("the sign-in page clears reply drafts left in the tab", async ({ page }) => {
    await page.goto("/sign-in");
    await page.evaluate(() => {
      window.sessionStorage.setItem("support-copilot:reply-draft:abc", "Unsent edit");
      window.sessionStorage.setItem("unrelated", "kept");
    });
    await page.reload();
    await page.waitForLoadState("networkidle");
    await expect
      .poll(() =>
        page.evaluate(() => window.sessionStorage.getItem("support-copilot:reply-draft:abc")),
      )
      .toBeNull();
    expect(await page.evaluate(() => window.sessionStorage.getItem("unrelated"))).toBe("kept");
  });

  test("API routes answer 401 without a session", async ({ request }) => {
    const response = await request.get("/api/tickets");
    expect(response.status()).toBe(401);
  });
});
