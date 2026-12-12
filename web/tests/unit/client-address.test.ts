import { describe, expect, it } from "vitest";
import { clientAddress, parseTrustedHops } from "@/lib/client-address";

describe("clientAddress", () => {
  it("ignores X-Forwarded-For with no trusted proxy, however it looks", () => {
    expect(clientAddress("203.0.113.9", 0)).toBeNull();
    expect(clientAddress("1.1.1.1, 2.2.2.2, 203.0.113.9", 0)).toBeNull();
    expect(clientAddress(null, 0)).toBeNull();
  });

  it("with one trusted proxy, takes the entry that proxy appended (the last)", () => {
    // The client sent "6.6.6.6" itself; the proxy appended the real socket address.
    expect(clientAddress("6.6.6.6, 203.0.113.9", 1)).toBe("203.0.113.9");
    expect(clientAddress("203.0.113.9", 1)).toBe("203.0.113.9");
  });

  it("with two trusted proxies, takes the second entry from the right", () => {
    expect(clientAddress("6.6.6.6, 203.0.113.9, 10.0.0.2", 2)).toBe("203.0.113.9");
    expect(clientAddress("2001:db8::7, 10.0.0.2", 2)).toBe("2001:db8::7");
  });

  it("returns null when the header is shorter than the trusted chain", () => {
    expect(clientAddress("203.0.113.9", 2)).toBeNull();
    expect(clientAddress(null, 1)).toBeNull();
    expect(clientAddress("", 1)).toBeNull();
  });

  it("returns null for malformed entries", () => {
    expect(clientAddress("not-an-ip", 1)).toBeNull();
    expect(clientAddress("203.0.113.9, ", 1)).toBeNull();
    expect(clientAddress("203.0.113.9:4444", 1)).toBeNull();
    expect(clientAddress("unknown", 1)).toBeNull();
    expect(clientAddress("203.0.113.9", 1.5)).toBeNull();
  });
});

describe("parseTrustedHops", () => {
  it.each([
    [undefined, 0],
    ["", 0],
    ["0", 0],
    ["1", 1],
    [" 2 ", 2],
    ["5", 5],
    ["6", 0],
    ["-1", 0],
    ["1.5", 0],
    ["two", 0],
  ])("%j is %i", (raw, hops) => {
    expect(parseTrustedHops(raw)).toBe(hops);
  });
});
