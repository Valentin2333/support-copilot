import { isIP } from "node:net";

/** Most proxy chains in front of one dashboard are short; more is a configuration mistake. */
export const MAX_TRUSTED_PROXY_HOPS = 5;

/**
 * The client's address for per-client rate limits, or null when it cannot be trusted.
 *
 * A client can send any X-Forwarded-For it likes, and Next.js only fills the header in when
 * it is missing, so the header alone proves nothing. Only entries appended by proxies we run
 * are trustworthy: with `trustedHops` proxies in front, each appends the address it saw, so the
 * client's address is the Nth entry from the right. With no trusted proxy (0), or a header too
 * short or malformed for the configured chain, the answer is null and callers fall back to
 * one shared key, so a spoofed header can never buy a fresh per-client budget.
 */
export function clientAddress(forwardedFor: string | null, trustedHops: number): string | null {
  if (!Number.isInteger(trustedHops) || trustedHops < 1 || !forwardedFor) return null;
  const entries = forwardedFor.split(",").map((entry) => entry.trim());
  if (entries.length < trustedHops) return null;
  const candidate = entries[entries.length - trustedHops];
  return candidate && isIP(candidate) !== 0 ? candidate : null;
}

/** TRUSTED_PROXY_HOPS: a whole number from 0 to 5; anything else means 0 (trust no header). */
export function parseTrustedHops(raw: string | undefined): number {
  if (!raw || !/^\d+$/.test(raw.trim())) return 0;
  const hops = Number.parseInt(raw.trim(), 10);
  return hops <= MAX_TRUSTED_PROXY_HOPS ? hops : 0;
}
