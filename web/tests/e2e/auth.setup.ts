import { expect, test as setup } from "@playwright/test";
import { OPERATOR, password } from "./support";

setup("sign in once for the signed-in tests", async ({ page }) => {
  await page.goto("/sign-in");
  await page.getByLabel("Your name").fill(OPERATOR);
  await page.getByLabel("Team password").fill(password());
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/inbox/);
  await page.context().storageState({ path: "tests/e2e/.auth/operator.json" });
});
