import { defineConfig, devices } from "@playwright/test";

/**
 * Functional tests against a running stack: the API (LLM_MOCK=true, seeded with
 * `seed_demo --extra 60`) and this dashboard. Both are started outside Playwright, with
 * the same throwaway secrets in the environment; see web/README.md "End-to-end tests".
 * Tests change tickets, so they run one at a time.
 */
export default defineConfig({
  testDir: "./tests/e2e",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 15_000 },
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://127.0.0.1:3000",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    { name: "setup", testMatch: /auth\.setup\.ts/ },
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 1440, height: 900 },
        storageState: "tests/e2e/.auth/operator.json",
      },
      dependencies: ["setup"],
      testIgnore: /auth\.setup\.ts|sign-in\.spec\.ts/,
    },
    {
      name: "signed-out",
      use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } },
      testMatch: /sign-in\.spec\.ts/,
    },
  ],
});
