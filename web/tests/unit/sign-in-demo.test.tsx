import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// The sign-in page shows the demo password only when the dashboard's DEMO_MODE and the API's
// demo_mode agree (the API is what stops emails); any mismatch or an unreadable config hides
// it, and the config is not read at all on non-demo deployments.
const PASSWORD = "demo-password-1234";

const mocks = vi.hoisted(() => ({
  webDemoFlag: vi.fn(),
  readDashboardConfig: vi.fn(),
}));

vi.mock("server-only", () => ({}));
vi.mock("@/lib/server/env", () => ({
  apiBaseUrl: () => "http://api.invalid",
  dashboardPassword: () => PASSWORD,
  sessionSecret: () => "s".repeat(48),
  webDemoFlag: mocks.webDemoFlag,
}));
vi.mock("@/lib/server/data", () => ({ readDashboardConfig: mocks.readDashboardConfig }));
vi.mock("@/app/sign-in/sign-in-form", () => ({ SignInForm: () => <form data-form="" /> }));

const { default: SignInPage } = await import("@/app/sign-in/page");

async function render(): Promise<string> {
  const page = await SignInPage({ searchParams: Promise.resolve({}) });
  return renderToStaticMarkup(page);
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response("{}", { status: 200 })),
  );
});
afterEach(() => vi.unstubAllGlobals());

describe("demo access on the sign-in page", () => {
  it("web DEMO_MODE and API demo_mode both on: the password is shown", async () => {
    mocks.webDemoFlag.mockReturnValue(true);
    mocks.readDashboardConfig.mockResolvedValue({ demo_mode: true });
    const html = await render();
    expect(html).toContain("Demo access");
    expect(html).toContain(PASSWORD);
  });

  it("web DEMO_MODE on, API not in demo mode: no password, plain sign-in", async () => {
    mocks.webDemoFlag.mockReturnValue(true);
    mocks.readDashboardConfig.mockResolvedValue({ demo_mode: false });
    const html = await render();
    expect(html).not.toContain(PASSWORD);
    expect(html).not.toContain("Demo access");
    expect(html).toContain("data-form");
  });

  it("API in demo mode, web DEMO_MODE off: no password, and the config is not read", async () => {
    mocks.webDemoFlag.mockReturnValue(false);
    mocks.readDashboardConfig.mockResolvedValue({ demo_mode: true });
    const html = await render();
    expect(html).not.toContain(PASSWORD);
    expect(mocks.readDashboardConfig).not.toHaveBeenCalled();
  });

  it("config unreadable: fail closed, no password", async () => {
    mocks.webDemoFlag.mockReturnValue(true);
    mocks.readDashboardConfig.mockResolvedValue(null);
    const html = await render();
    expect(html).not.toContain(PASSWORD);
    expect(html).not.toContain("Demo access");
  });
});
