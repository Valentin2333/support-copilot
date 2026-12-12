import { describe, expect, it } from "vitest";
import { EMPTY_VALUES, EXAMPLES, retryAfterMinutes, validateTestEmail } from "@/lib/test-email";

describe("test email validation", () => {
  it("accepts every example", () => {
    for (const example of EXAMPLES) expect(validateTestEmail(example.values).ok).toBe(true);
  });

  it("requires an address and a message", () => {
    const result = validateTestEmail(EMPTY_VALUES);
    expect(result.ok).toBe(false);
    if (!result.ok) expect(Object.keys(result.errors).sort()).toEqual(["from_email", "text"]);
  });

  it.each([
    "not-an-address",
    "a@b",
    "a,b@example.com",
    "Jane <jane@example.com>",
    "jane@exa mple.com",
    "ja‮ne@example.com",
  ])("refuses the address %s", (address) => {
    const result = validateTestEmail({ ...EMPTY_VALUES, text: "Hi", from_email: address });
    expect(result.ok).toBe(false);
  });

  it("refuses control characters but keeps tabs and newlines", () => {
    const base = { ...EMPTY_VALUES, from_email: "a@example.com" };
    expect(validateTestEmail({ ...base, text: "line one\n\tline two\r\n" }).ok).toBe(true);
    expect(validateTestEmail({ ...base, text: "bell\u0007" }).ok).toBe(false);
    expect(validateTestEmail({ ...base, text: "ok", subject: "nul\u0000" }).ok).toBe(false);
  });

  it("enforces the API's length limits", () => {
    const base = { ...EMPTY_VALUES, from_email: "a@example.com", text: "x" };
    expect(validateTestEmail({ ...base, text: "x".repeat(20_001) }).ok).toBe(false);
    expect(validateTestEmail({ ...base, subject: "x".repeat(501) }).ok).toBe(false);
    expect(validateTestEmail({ ...base, from_name: "x".repeat(201) }).ok).toBe(false);
  });

  it("rounds Retry-After up to minutes", () => {
    expect(retryAfterMinutes(1)).toBe(1);
    expect(retryAfterMinutes(61)).toBe(2);
    expect(retryAfterMinutes(null)).toBe(60);
  });
});
