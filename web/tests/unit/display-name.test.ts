import { describe, expect, it } from "vitest";
import { checkDisplayName, isReservedName, MAX_NAME_CHARS, safeNextPath } from "@/lib/display-name";

describe("checkDisplayName", () => {
  it("accepts ordinary names and trims them", () => {
    expect(checkDisplayName("  Dana Ø'Brien ")).toEqual({ ok: true, name: "Dana Ø'Brien" });
    expect(checkDisplayName("Zoë-Ann Müller")).toMatchObject({ ok: true });
    expect(checkDisplayName("李小龍")).toMatchObject({ ok: true });
  });

  it("normalises like the API (NFKC) before counting", () => {
    expect(checkDisplayName("Ｄａｎａ")).toEqual({ ok: true, name: "Dana" });
    expect(checkDisplayName("Dana\u00a0Smith")).toEqual({ ok: true, name: "Dana Smith" });
    // One character that NFKC expands to 18: 5 of them are over 80.
    expect(checkDisplayName("\ufdfa".repeat(5)).ok).toBe(false);
  });

  it("counts characters, not UTF-16 units, up to 80", () => {
    expect(checkDisplayName("a".repeat(MAX_NAME_CHARS))).toMatchObject({ ok: true });
    expect(checkDisplayName("a".repeat(MAX_NAME_CHARS + 1))).toMatchObject({ ok: false });
    expect(checkDisplayName("😀".repeat(MAX_NAME_CHARS))).toMatchObject({ ok: true });
  });

  it.each([
    ["empty", "   "],
    ["a line break", "Dana\nSmith"],
    ["a tab", "Dana\tSmith"],
    ["a bidi override", "Dana\u202eSmith"],
    ["a zero-width space", "Dana\u200bSmith"],
    ["a control character", "Dana\u0007"],
  ])("refuses %s", (_label, name) => {
    expect(checkDisplayName(name).ok).toBe(false);
  });

  it.each([
    "policy_gate",
    "Policy Gate",
    "POLICY-GATE",
    "p0licy gate",
    "po1icy_gate",
    "staff",
    "S t a f f",
    "Auto",
    "auto.",
    "System",
    "ѕystem", // Cyrillic dze
    "аuto", // Cyrillic a
    "ＳＹＳＴＥＭ", // full-width
    "sÿstém",
  ])("refuses the reserved look-alike %s", (name) => {
    expect(isReservedName(name)).toBe(true);
    const result = checkDisplayName(name);
    expect(result.ok).toBe(false);
  });

  it.each(["Autumn", "Staffan", "Systems team lead", "Gate keeper", "Polly"])(
    "allows %s",
    (name) => {
      expect(isReservedName(name)).toBe(false);
    },
  );
});

describe("safeNextPath", () => {
  it.each([
    [null, "/inbox"],
    ["/tickets/abc", "/tickets/abc"],
    ["https://evil.example", "/inbox"],
    ["//evil.example", "/inbox"],
    ["/\\evil.example", "/inbox"],
    ["/sign-in?next=/x", "/inbox"],
    ["/api/tickets", "/inbox"],
    ["/inbox?view=all#top", "/inbox?view=all#top"],
    // Tabs and newlines are dropped by URL parsers: "/\t/evil" would become "//evil".
    ["/\t/evil.example", "/inbox"],
    ["/\n/evil.example", "/inbox"],
    ["/\r/evil.example", "/inbox"],
    ["/\u0000/evil.example", "/inbox"],
    ["/\u007f/evil.example", "/inbox"],
    ["\t//evil.example", "/inbox"],
    ["/\\/evil.example", "/inbox"],
    // Percent-encoded control characters stay encoded: still a path on this site.
    ["/%09/evil.example", "/%09/evil.example"],
    ["/%2F%2Fevil.example", "/%2F%2Fevil.example"],
    // Dot segments resolve on this site, never off it.
    ["/../../evil.example", "/evil.example"],
    ["/x/../sign-in", "/inbox"],
    // Dot segments that collapse into "//": checked again after normalising.
    ["/.//evil.com", "/inbox"],
    ["/x/..//evil.com", "/inbox"],
    ["/%2e//evil.com", "/inbox"],
    ["/%2e%2e//evil.com", "/inbox"],
    ["/x/%2E%2E//evil.com", "/inbox"],
    [`/${"a".repeat(2000)}`, "/inbox"],
  ])("%j becomes %s", (input, expected) => {
    expect(safeNextPath(input)).toBe(expected);
  });
});
