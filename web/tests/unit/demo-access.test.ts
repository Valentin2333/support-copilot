import { beforeEach, describe, expect, it, vi } from "vitest";

// D-50: a server warning once per process for each cause, with the cause only, never the
// password.
const PASSWORD = "demo-password-1234";

vi.mock("server-only", () => ({}));

async function freshModule() {
  vi.resetModules();
  return import("@/lib/server/demo-access");
}

describe("withheld demo password warning", () => {
  let warn: ReturnType<typeof vi.fn<(message: string) => void>>;
  beforeEach(() => {
    warn = vi.fn<(message: string) => void>();
  });

  it("API not in demo mode: warns once with the cause, never the password", async () => {
    const { signInDemoPassword } = await freshModule();
    for (let i = 0; i < 3; i++) {
      expect(signInDemoPassword(true, { demo_mode: false }, PASSWORD, warn)).toBeNull();
    }
    expect(warn).toHaveBeenCalledTimes(1);
    expect(warn.mock.calls[0]?.[0]).toContain("API demo_mode is false");
    expect(warn.mock.calls[0]?.[0]).not.toContain(PASSWORD);
  });

  it("config unreadable: warns once with that cause", async () => {
    const { signInDemoPassword } = await freshModule();
    expect(signInDemoPassword(true, null, PASSWORD, warn)).toBeNull();
    expect(signInDemoPassword(true, null, PASSWORD, warn)).toBeNull();
    expect(warn).toHaveBeenCalledTimes(1);
    expect(warn.mock.calls[0]?.[0]).toContain("dashboard config unreadable");
    expect(warn.mock.calls[0]?.[0]).not.toContain(PASSWORD);
  });

  it("each distinct cause is logged once", async () => {
    const { signInDemoPassword } = await freshModule();
    signInDemoPassword(true, null, PASSWORD, warn);
    signInDemoPassword(true, { demo_mode: false }, PASSWORD, warn);
    signInDemoPassword(true, null, PASSWORD, warn);
    signInDemoPassword(true, { demo_mode: false }, PASSWORD, warn);
    expect(warn.mock.calls.map(([message]) => message)).toEqual([
      "DEMO_MODE is true but the sign-in page shows no demo password: dashboard config unreadable.",
      "DEMO_MODE is true but the sign-in page shows no demo password: API demo_mode is false.",
    ]);
  });

  it("no warning when demo mode is confirmed or the web flag is off", async () => {
    const { signInDemoPassword } = await freshModule();
    expect(signInDemoPassword(true, { demo_mode: true }, PASSWORD, warn)).toBe(PASSWORD);
    expect(signInDemoPassword(false, null, PASSWORD, warn)).toBeNull();
    expect(signInDemoPassword(false, { demo_mode: true }, PASSWORD, warn)).toBeNull();
    expect(warn).not.toHaveBeenCalled();
  });
});
