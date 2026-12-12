import { beforeEach, describe, expect, it, vi } from "vitest";

const PASSWORD = "correct horse battery";

const mocks = vi.hoisted(() => ({
  dashboardPassword: vi.fn(),
  sessionSecret: vi.fn(),
  check: vi.fn(),
  recordFailure: vi.fn(),
  startSession: vi.fn(),
  redirect: vi.fn((to: string) => {
    throw new Error(`REDIRECT ${to}`);
  }),
}));

vi.mock("next/navigation", () => ({ redirect: mocks.redirect }));
vi.mock("@/lib/server/env", () => ({
  dashboardPassword: mocks.dashboardPassword,
  sessionSecret: mocks.sessionSecret,
}));
vi.mock("@/lib/server/limits", () => ({
  signInGate: async () => ({ check: mocks.check, recordFailure: mocks.recordFailure }),
}));
vi.mock("@/lib/server/session", () => ({ startSession: mocks.startSession }));

const { signIn } = await import("@/app/sign-in/actions");

const EMPTY = { name: "", errors: {} };

function form(fields: Record<string, string>) {
  const data = new FormData();
  for (const [key, value] of Object.entries(fields)) data.set(key, value);
  return data;
}

beforeEach(() => {
  vi.clearAllMocks();
  mocks.dashboardPassword.mockReturnValue(PASSWORD);
  mocks.sessionSecret.mockReturnValue("s".repeat(48));
  mocks.check.mockReturnValue({ ok: true });
});

describe("signIn", () => {
  it("signs in and redirects to a safe next path", async () => {
    await expect(
      signIn(EMPTY, form({ name: "Dana", password: PASSWORD, next: "/tickets/abc?x=1" })),
    ).rejects.toThrow("REDIRECT /tickets/abc?x=1");
    expect(mocks.startSession).toHaveBeenCalledWith("Dana");
    expect(mocks.recordFailure).not.toHaveBeenCalled();
  });

  it.each([
    ["https://evil.example/", "/inbox"],
    ["//evil.example", "/inbox"],
    ["/\t/evil.example", "/inbox"],
    ["/sign-in", "/inbox"],
    ["/.//evil.com", "/inbox"],
    ["/x/..//evil.com", "/inbox"],
    ["/%2e//evil.com", "/inbox"],
    ["/%2e%2e//evil.com", "/inbox"],
  ])("never redirects off the site (next=%j)", async (next, expected) => {
    await expect(signIn(EMPTY, form({ name: "Dana", password: PASSWORD, next }))).rejects.toThrow(
      `REDIRECT ${expected}`,
    );
  });

  it("refuses a wrong password, counts the failure and starts no session", async () => {
    const state = await signIn(EMPTY, form({ name: "Dana", password: "wrong password!" }));
    expect(state.errors.password).toBe("That password is not right. Check it with your team lead.");
    expect(state.name).toBe("Dana");
    expect(mocks.recordFailure).toHaveBeenCalledTimes(1);
    expect(mocks.startSession).not.toHaveBeenCalled();
  });

  it("does not count an empty password or a refused name as a guess", async () => {
    const empty = await signIn(EMPTY, form({ name: "Dana", password: "" }));
    expect(empty.errors.password).toBe("Enter the team password.");
    const reserved = await signIn(EMPTY, form({ name: "Policy Gate", password: PASSWORD }));
    expect(reserved.errors.name).toMatch(/reserved for the system/);
    expect(mocks.recordFailure).not.toHaveBeenCalled();
    expect(mocks.startSession).not.toHaveBeenCalled();
  });

  it("refuses while rate-limited without checking the password", async () => {
    mocks.check.mockReturnValue({ ok: false, retryAfterS: 42 });
    const state = await signIn(EMPTY, form({ name: "Dana", password: PASSWORD }));
    expect(state).toMatchObject({ notice: "rate_limited", retryAfterS: 42 });
    expect(mocks.startSession).not.toHaveBeenCalled();
    expect(mocks.recordFailure).not.toHaveBeenCalled();
  });

  it("refuses when the dashboard is not configured", async () => {
    mocks.dashboardPassword.mockReturnValue(null);
    const state = await signIn(EMPTY, form({ name: "Dana", password: PASSWORD }));
    expect(state.notice).toBe("not_configured");
    mocks.dashboardPassword.mockReturnValue(PASSWORD);
    mocks.sessionSecret.mockReturnValue(null);
    expect((await signIn(EMPTY, form({ name: "Dana", password: PASSWORD }))).notice).toBe(
      "not_configured",
    );
    expect(mocks.check).not.toHaveBeenCalled();
    expect(mocks.startSession).not.toHaveBeenCalled();
  });

  it("refuses oversized input before anything else", async () => {
    const state = await signIn(EMPTY, form({ name: "x".repeat(1001), password: PASSWORD }));
    expect(state.errors.name).toBe("Enter your name.");
    expect(mocks.startSession).not.toHaveBeenCalled();
  });
});
