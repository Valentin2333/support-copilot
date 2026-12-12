import { describe, expect, it } from "vitest";
import {
  cookieShouldBeSecure,
  createSessionToken,
  isUsableSecret,
  SESSION_MAX_AGE_S,
  verifySessionToken,
} from "@/lib/session-token";

const SECRET = "test-only-session-secret-0123456789abcdef";
const NOW = 1_765_450_800;

describe("session tokens", () => {
  it("round-trips the operator's name", async () => {
    const token = await createSessionToken(SECRET, "Dana Ø'Brien", NOW);
    const result = await verifySessionToken(SECRET, token, NOW + 60);
    expect(result.ok).toBe(true);
    if (result.ok) {
      expect(result.session.name).toBe("Dana Ø'Brien");
      expect(result.session.exp).toBe(NOW + SESSION_MAX_AGE_S);
      expect(result.session.sid.length).toBeGreaterThan(16);
    }
  });

  it("rejects a token signed with another secret", async () => {
    const token = await createSessionToken(`${SECRET}-other`, "Dana", NOW);
    expect(await verifySessionToken(SECRET, token, NOW)).toEqual({ ok: false, reason: "invalid" });
  });

  it("rejects a token whose payload was changed", async () => {
    const token = await createSessionToken(SECRET, "Dana", NOW);
    const [, signature] = token.split(".");
    const forged = Buffer.from(
      JSON.stringify({ v: 1, sid: "x".repeat(24), name: "policy_gate", iat: NOW, exp: NOW + 9e9 }),
    ).toString("base64url");
    expect(await verifySessionToken(SECRET, `${forged}.${signature}`, NOW)).toEqual({
      ok: false,
      reason: "invalid",
    });
  });

  it("expires after its max age", async () => {
    const token = await createSessionToken(SECRET, "Dana", NOW, 60);
    expect(await verifySessionToken(SECRET, token, NOW + 59)).toMatchObject({ ok: true });
    expect(await verifySessionToken(SECRET, token, NOW + 60)).toEqual({
      ok: false,
      reason: "expired",
    });
  });

  it("refuses tokens issued in the future", async () => {
    const token = await createSessionToken(SECRET, "Dana", NOW + 3600);
    expect(await verifySessionToken(SECRET, token, NOW)).toEqual({ ok: false, reason: "invalid" });
  });

  it.each([undefined, "", "abc", "a.b.c", "x".repeat(2000), "e30.AAAA"])(
    "refuses malformed %s",
    async (token) => {
      const result = await verifySessionToken(SECRET, token, NOW);
      expect(result.ok).toBe(false);
    },
  );

  it("needs a long secret", () => {
    expect(isUsableSecret(undefined)).toBe(false);
    expect(isUsableSecret("short")).toBe(false);
    expect(isUsableSecret(SECRET)).toBe(true);
  });

  it("sets Secure except for plain-HTTP loopback", () => {
    expect(cookieShouldBeSecure("127.0.0.1:3000", null)).toBe(false);
    expect(cookieShouldBeSecure("localhost:3000", "http")).toBe(false);
    expect(cookieShouldBeSecure("[::1]:3000", null)).toBe(false);
    expect(cookieShouldBeSecure("localhost:3000", "https")).toBe(true);
    expect(cookieShouldBeSecure("copilot.example.com", null)).toBe(true);
  });
});
