/**
 * The operator's display name, checked with the API's rules for X-Copilot-Actor
 * (api/app/auth/dashboard.py `parse_actor`): 1 to 80 characters after trimming, printable
 * (no control, formatting, bidi or zero-width characters, no line breaks, no spaces other
 * than the plain space), and not a name that reads like one the system uses. The API is
 * the authority; this check gives a friendly message at sign-in instead of a failed
 * decision later, and is deliberately at least as strict.
 */
export const MAX_NAME_CHARS = 80;
const RESERVED = ["policy_gate", "policy gate", "staff", "auto", "system"];

// Look-alikes: digits and symbols used as letters, and Cyrillic or Greek letters that look
// Latin. Ambiguous strokes (1, i, l, |, !) all fold to "l".
const LOOK_ALIKES: Record<string, string> = {
  "0": "o",
  "1": "l",
  "!": "l",
  "|": "l",
  i: "l",
  "3": "e",
  "4": "a",
  "@": "a",
  "5": "s",
  $: "s",
  "7": "t",
  "+": "t",
  "9": "g",
  а: "a",
  в: "b",
  е: "e",
  к: "k",
  м: "m",
  н: "h",
  о: "o",
  р: "p",
  с: "c",
  т: "t",
  у: "y",
  х: "x",
  ѕ: "s",
  і: "l",
  ј: "j",
  ү: "y",
  α: "a",
  β: "b",
  ε: "e",
  η: "n",
  ι: "l",
  κ: "k",
  ν: "v",
  ο: "o",
  ρ: "p",
  τ: "t",
  υ: "u",
  χ: "x",
};

/** A comparison key: compatibility-folded, lower case, look-alikes mapped, letters only. */
export function reservedKey(name: string): string {
  const folded = name.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase();
  return [...folded]
    .map((char) => LOOK_ALIKES[char] ?? char)
    .join("")
    .replace(/[^a-z]/g, "");
}

const RESERVED_KEYS = new Set(RESERVED.map(reservedKey));

export function isReservedName(name: string): boolean {
  return RESERVED_KEYS.has(reservedKey(name));
}
// Python's str.isprintable() is false for these categories (and for every space but " ").
const NOT_PRINTABLE = /[\p{Cc}\p{Cf}\p{Cs}\p{Co}\p{Cn}\p{Zl}\p{Zp}]|(?! )\p{Zs}/u;

export type NameCheck = { ok: true; name: string } | { ok: false; message: string };

export function checkDisplayName(raw: string): NameCheck {
  // Like the API: NFKC first (full-width and other compatibility forms become plain
  // characters), then trim, then count code points. The stored name is this form.
  const name = raw.normalize("NFKC").trim();
  if (name.length === 0)
    return { ok: false, message: "Enter your name. It is shown on the decisions you make." };
  if ([...name].length > MAX_NAME_CHARS) {
    return { ok: false, message: `Use ${MAX_NAME_CHARS} characters or fewer.` };
  }
  if (NOT_PRINTABLE.test(name)) {
    return { ok: false, message: "Use letters, numbers, spaces and punctuation only." };
  }
  if (isReservedName(name)) {
    return {
      ok: false,
      message:
        "This name is reserved for the system, so decisions under it could be mistaken for automatic ones. Use your own name.",
    };
  }
  return { ok: true, name };
}

const DEFAULT_NEXT = "/inbox";
const MAX_NEXT_CHARS = 2000;
// Browsers' URL parsers drop tabs and newlines and treat "\" like "/", so "/\t/evil.example"
// would become "//evil.example". Any control character or backslash is refused outright.
// biome-ignore lint/suspicious/noControlCharactersInRegex: matching control characters is the point
const UNSAFE_NEXT_CHARS = /[\u0000-\u001f\u007f\\]/;
const SAME_SITE = "http://same-site.invalid";

/**
 * Only same-site paths are allowed as the post-sign-in destination: a relative path with no
 * control characters or backslashes, which a URL parser resolves to this site's origin.
 * Returns only the path, query and fragment.
 */
export function safeNextPath(next: string | null | undefined): string {
  if (!next || next.length > MAX_NEXT_CHARS) return DEFAULT_NEXT;
  if (!next.startsWith("/") || next.startsWith("//") || UNSAFE_NEXT_CHARS.test(next)) {
    return DEFAULT_NEXT;
  }
  let url: URL;
  try {
    url = new URL(next, SAME_SITE);
  } catch {
    return DEFAULT_NEXT;
  }
  if (url.origin !== SAME_SITE) return DEFAULT_NEXT;
  // Dot segments are resolved now ("/.//evil" and "/%2e//evil" become "//evil"), so the
  // result is checked again: a browser would read "//evil" as another site.
  const { pathname } = url;
  const result = `${pathname}${url.search}${url.hash}`;
  if (result.startsWith("//") || UNSAFE_NEXT_CHARS.test(result)) return DEFAULT_NEXT;
  if (pathname.startsWith("/sign-in") || pathname === "/api" || pathname.startsWith("/api/")) {
    return DEFAULT_NEXT;
  }
  return result;
}
