/**
 * Operator sessions: a signed, expiring cookie value. No session store and no auth library.
 *
 *   value = base64url(JSON payload) + "." + base64url(HMAC-SHA256(SESSION_SECRET, payload part))
 *
 * HMAC is computed and checked with Web Crypto (`crypto.subtle.verify` compares in constant
 * time), so the same code runs in the proxy and in server code. The payload is not secret
 * (it holds the display name), only tamper-proof. Sessions cannot be revoked one by one:
 * rotating SESSION_SECRET signs everyone out.
 */
import { z } from "zod";
import { fromBase64Url, fromUtf8, hmacKey, toBase64Url, utf8 } from "./encoding";

export const SESSION_COOKIE = "sc_session";
export const SESSION_MAX_AGE_S = 12 * 60 * 60;
export const MIN_SESSION_SECRET_CHARS = 32;
/** Clock skew tolerated for `iat` in the future. */
const SKEW_S = 60;

const payloadSchema = z.object({
  v: z.literal(1),
  sid: z.string().min(16).max(64),
  name: z.string().min(1).max(80),
  iat: z.number().int(),
  exp: z.number().int(),
});

export type Session = z.infer<typeof payloadSchema>;

export type VerifyResult =
  | { ok: true; session: Session }
  | { ok: false; reason: "missing" | "invalid" | "expired" };

export function isUsableSecret(secret: string | undefined): secret is string {
  return typeof secret === "string" && secret.length >= MIN_SESSION_SECRET_CHARS;
}

export function newSessionId(): string {
  return toBase64Url(crypto.getRandomValues(new Uint8Array(18)));
}

export async function createSessionToken(
  secret: string,
  name: string,
  nowS: number = Math.floor(Date.now() / 1000),
  maxAgeS: number = SESSION_MAX_AGE_S,
): Promise<string> {
  const payload: Session = { v: 1, sid: newSessionId(), name, iat: nowS, exp: nowS + maxAgeS };
  const body = toBase64Url(utf8(JSON.stringify(payload)));
  const key = await hmacKey(secret, "sign");
  const signature = await crypto.subtle.sign("HMAC", key, utf8(body));
  return `${body}.${toBase64Url(signature)}`;
}

export async function verifySessionToken(
  secret: string,
  token: string | undefined,
  nowS: number = Math.floor(Date.now() / 1000),
): Promise<VerifyResult> {
  if (!token) return { ok: false, reason: "missing" };
  if (token.length > 1024) return { ok: false, reason: "invalid" };
  const parts = token.split(".");
  if (parts.length !== 2) return { ok: false, reason: "invalid" };
  const [body, signaturePart] = parts as [string, string];
  const signature = fromBase64Url(signaturePart);
  if (signature?.length !== 32) return { ok: false, reason: "invalid" };

  const key = await hmacKey(secret, "verify");
  const valid = await crypto.subtle.verify("HMAC", key, signature, utf8(body));
  if (!valid) return { ok: false, reason: "invalid" };

  const session = parsePayload(body);
  if (!session) return { ok: false, reason: "invalid" };
  if (session.iat > nowS + SKEW_S) return { ok: false, reason: "invalid" };
  if (session.exp <= nowS) return { ok: false, reason: "expired" };
  return { ok: true, session };
}

function parsePayload(body: string): Session | null {
  const bytes = fromBase64Url(body);
  if (!bytes) return null;
  try {
    const parsed = payloadSchema.safeParse(JSON.parse(fromUtf8(bytes)));
    return parsed.success ? parsed.data : null;
  } catch {
    return null;
  }
}

/**
 * The cookie is Secure everywhere except plain-HTTP loopback development, where browsers
 * would otherwise refuse it. Over plain HTTP on any other host, sign-in does not stick:
 * that is deliberate (serve the dashboard over HTTPS).
 */
export function cookieShouldBeSecure(host: string | null, forwardedProto: string | null): boolean {
  if (forwardedProto?.split(",")[0]?.trim() === "https") return true;
  const hostname = (host ?? "").replace(/:\d+$/, "").replace(/^\[|\]$/g, "");
  return !["localhost", "127.0.0.1", "::1"].includes(hostname);
}
