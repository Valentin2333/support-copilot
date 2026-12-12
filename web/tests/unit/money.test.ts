import { describe, expect, it } from "vitest";
import { multiplyAmount } from "@/lib/money";

describe("multiplyAmount", () => {
  it("multiplies a decimal string exactly", () => {
    expect(multiplyAmount("24.00", 4)).toBe("96.00");
    expect(multiplyAmount("0.10", 3)).toBe("0.30");
    expect(multiplyAmount("19.99", 1)).toBe("19.99");
    expect(multiplyAmount("1500", 2)).toBe("3000");
  });

  it("keeps small amounts padded", () => {
    expect(multiplyAmount("0.05", 1)).toBe("0.05");
    expect(multiplyAmount("0.00", 7)).toBe("0.00");
  });

  it("refuses values it cannot multiply exactly", () => {
    expect(multiplyAmount("abc", 2)).toBeNull();
    expect(multiplyAmount("1e3", 2)).toBeNull();
    expect(multiplyAmount("24.00", 1.5)).toBeNull();
    expect(multiplyAmount("24.00", -1)).toBeNull();
  });
});
