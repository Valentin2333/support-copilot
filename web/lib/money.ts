/**
 * Exact decimal multiplication for a line total: "24.00" × 4 → "96.00". Works on the
 * decimal string, so no floating-point rounding can change an amount shown in a money
 * decision. Returns null when the amount is not a plain decimal or the quantity is not an
 * integer.
 */
export function multiplyAmount(amount: string, quantity: number): string | null {
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(amount.trim());
  if (!match || !Number.isSafeInteger(quantity) || quantity < 0) return null;
  const [, sign = "", whole = "0", fraction = ""] = match;
  const units = BigInt(`${whole}${fraction}`) * BigInt(quantity);
  const digits = units.toString().padStart(fraction.length + 1, "0");
  const integerPart = digits.slice(0, digits.length - fraction.length);
  const fractionPart = fraction ? `.${digits.slice(digits.length - fraction.length)}` : "";
  const negative = sign === "-" && units !== 0n;
  return `${negative ? "-" : ""}${integerPart}${fractionPart}`;
}
