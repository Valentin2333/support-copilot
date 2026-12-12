import { expect, type Page, test } from "@playwright/test";
import {
  createN8nTicket,
  createTestFormTicket,
  EMAILS,
  failDelivery,
  openTicket,
  runSql,
  waitUntilProcessed,
} from "./support";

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

  for (const width of [768, 1280, 1440]) {
    test(`the inbox filters keep visible labels and readable values at ${width} px (M2, D-45)`, async ({
      page,
    }) => {
      await page.setViewportSize({ width, height: 900 });
      await page.goto("/inbox?view=all");
      await page.waitForLoadState("networkidle");

      const search = page.getByLabel("Search subject or email");
      const searchLabel = page.locator('label[for="queue-search"]');
      await expect(searchLabel).toBeVisible();
      await expect(search).toBeVisible();

      const category = page.locator("#queue-category");
      await expect(page.locator('label[for="queue-category"]')).toBeVisible();
      await expect(page.locator('label[for="queue-category"]')).toHaveText("Category");
      const box = await category.boundingBox();
      expect(box?.width ?? 0).toBeGreaterThanOrEqual(160);

      if (width >= 1280) {
        // One row in the queue column, visible label "Search", short placeholder.
        const searchBox = await search.boundingBox();
        expect(Math.abs((searchBox?.y ?? 0) - (box?.y ?? 1))).toBeLessThanOrEqual(1);
        await expect(search).toHaveAttribute("placeholder", "Subject or email");
        // Only "Search" shows; " subject or email" is visually hidden but stays in the name.
        const hiddenPart = searchLabel.locator("span");
        await expect(hiddenPart).toHaveText(" subject or email");
        expect(
          await hiddenPart.evaluate((span) => span.getBoundingClientRect().width),
        ).toBeLessThanOrEqual(1);
      }

      await category.selectOption("product_question");
      await expect(page).toHaveURL(/category=product_question/);
      await expect(category).toHaveValue("product_question");
      // "Product question", the longest value, fits inside the select's text box.
      const fits = await category.evaluate((select) => {
        const element = select as HTMLSelectElement;
        const style = getComputedStyle(element);
        const context = document.createElement("canvas").getContext("2d");
        if (!context) return false;
        context.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
        const text = context.measureText(element.selectedOptions[0]?.text ?? "").width;
        const room =
          element.clientWidth -
          Number.parseFloat(style.paddingLeft) -
          Number.parseFloat(style.paddingRight);
        return text <= room;
      });
      expect(fits).toBe(true);
    });
  }

  test("the first queue row stays high at 1440 px with both notices (N2, D-45)", async ({
    page,
  }) => {
    // Needs a failed reply; the demo never sends one (ADR 0009).
    test.skip(process.env.E2E_DEMO === "true", "no failed replies in demo mode");
    // Make one, so the test does not depend on what earlier runs left in the database.
    const { id } = await createN8nTicket(EMAILS.unknownOrder, "notices");
    expect((await waitUntilProcessed(id)).status).toBe("awaiting_approval");
    await openTicket(page, id);
    await page.getByRole("button", { name: "Approve and send" }).click();
    await expect(page.getByTestId("decision-record")).toBeVisible();
    await failDelivery(id, "SMTP 550: mailbox unavailable");
    await page.goto("/inbox");
    await page.waitForLoadState("networkidle");
    await expect(page.getByTestId("orientation")).toBeVisible();
    await expect(page.getByTestId("delivery-notice")).toBeVisible();
    const firstRow = page.locator("[data-queue-row]").first();
    await expect(firstRow).toBeVisible();
    // The budget is for the queue itself; a demo banner above the shell adds its own height.
    const banner = page.getByTestId("demo-banner");
    const bannerHeight = (await banner.count()) ? ((await banner.boundingBox())?.height ?? 0) : 0;
    const top = ((await firstRow.boundingBox())?.y ?? Number.POSITIVE_INFINITY) - bannerHeight;
    process.stdout.write(
      `first queue row top at 1440x900 with both notices: ${Math.round(top)} px below the banner\n`,
    );
    expect(top).toBeLessThanOrEqual(500);
  });

  test("queue row metadata stays on one line (N3, D-46)", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/inbox?view=all");
    await page.waitForLoadState("networkidle");
    await expect(page.locator("[data-queue-row]").first()).toBeVisible();
    const problems = await page.locator('[data-testid="row-meta"]').evaluateAll((lines) =>
      lines.flatMap((line) => {
        const order = line.querySelector('[data-testid="row-order"]');
        const badges = line.firstElementChild;
        if (!order || !badges) return [];
        const lineBox = line.getBoundingClientRect();
        const orderBox = order.getBoundingClientRect();
        const issues: string[] = [];
        // The order number never drops to a line of its own: it sits beside the badges.
        if (badges.children.length > 0 && orderBox.left < badges.getBoundingClientRect().right) {
          issues.push("order number below the badges");
        }
        // When badges, order number and confidence fit, the line is one row high.
        const fixed = [...badges.children, order, order.nextElementSibling].filter(
          (element): element is Element =>
            element !== null && element.getAttribute("data-testid") !== "row-category",
        );
        const gap = 8;
        const needed =
          fixed.reduce((sum, element) => sum + element.getBoundingClientRect().width, 0) +
          gap * (fixed.length - 1);
        if (needed <= lineBox.width && lineBox.height > 24) issues.push("wrapped although it fits");
        return issues.map((issue) => `${issue}: ${line.textContent}`);
      }),
    );
    expect(problems).toEqual([]);
  });
});

test.describe("review round 3", () => {
  test("at 1280 px the category select shows “Product question” in full (R3-1)", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/inbox?view=all");
    await page.waitForLoadState("networkidle");
    const category = page.locator("#queue-category");
    await category.selectOption("product_question");
    await expect(category).toHaveValue("product_question");
    const { scrollWidth, clientWidth } = await category.evaluate((select) => ({
      scrollWidth: select.scrollWidth,
      clientWidth: select.clientWidth,
    }));
    expect(scrollWidth).toBeLessThanOrEqual(clientWidth);
  });

  test("order number and confidence sit on the first badge line (R3-2, D-47)", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/inbox?view=all");
    await page.waitForLoadState("networkidle");
    await expect(page.locator("[data-queue-row]").first()).toBeVisible();
    const misaligned = await page.locator('[data-testid="row-meta"]').evaluateAll((lines) =>
      lines.flatMap((line) => {
        const firstBadge = line.firstElementChild?.firstElementChild;
        if (!firstBadge) return [];
        const top = firstBadge.getBoundingClientRect().top;
        return ['[data-testid="row-order"]', '[data-testid="row-confidence"]'].flatMap(
          (selector) => {
            const item = line.querySelector(selector);
            if (!item) return [];
            return Math.abs(item.getBoundingClientRect().top - top) <= 1
              ? []
              : [`${selector} not on the first badge line: ${line.textContent}`];
          },
        );
      }),
    );
    expect(misaligned).toEqual([]);
  });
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
