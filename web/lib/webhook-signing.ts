/**
 * Signs requests to the API's signed webhooks, byte for byte like api/app/intake/signing.py.
 * The dashboard only calls `POST /webhooks/test-form`, signed with TEST_FORM_SECRET:
 *
 *   X-Copilot-Timestamp: <unix seconds>
 *   X-Copilot-Signature: v1=<hex HMAC-SHA256(secret, "v1:{ts}:{METHOD}:{path}:" + raw body)>
 *
 * The caller must send exactly the `body` string it signed.
 */
import { hmacKey, toHex, utf8 } from "./encoding";

export const TIMESTAMP_HEADER = "X-Copilot-Timestamp";
export const SIGNATURE_HEADER = "X-Copilot-Signature";
export const MIN_WEBHOOK_SECRET_CHARS = 32;
export const TEST_FORM_PATH = "/webhooks/test-form";

export function signingString(timestamp: number, method: string, path: string, body: string) {
  return `v1:${timestamp}:${method.toUpperCase()}:${path}:${body}`;
}

export async function signRequest(
  secret: string,
  timestamp: number,
  method: string,
  path: string,
  body: string,
): Promise<string> {
  const key = await hmacKey(secret, "sign");
  const digest = await crypto.subtle.sign(
    "HMAC",
    key,
    utf8(signingString(timestamp, method, path, body)),
  );
  return `v1=${toHex(digest)}`;
}

export async function signedHeaders(
  secret: string,
  method: string,
  path: string,
  body: string,
  timestamp: number = Math.floor(Date.now() / 1000),
): Promise<Record<string, string>> {
  return {
    [TIMESTAMP_HEADER]: String(timestamp),
    [SIGNATURE_HEADER]: await signRequest(secret, timestamp, method, path, body),
  };
}
