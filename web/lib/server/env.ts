import "server-only";
import { parseTrustedHops } from "@/lib/client-address";
import { isUsableSecret } from "@/lib/session-token";
import { MIN_WEBHOOK_SECRET_CHARS } from "@/lib/webhook-signing";

/**
 * The dashboard server's configuration, read from the environment on every call (so tests
 * and a restarted container see changes). Documented in web/README.md. None of these ever
 * reaches the browser: there is no NEXT_PUBLIC_ variable in this app.
 */
export function apiBaseUrl(): string {
  return (process.env.DASHBOARD_API_URL ?? "http://127.0.0.1:8000").replace(/\/+$/, "");
}

export function apiToken(): string | null {
  const token = process.env.DASHBOARD_API_TOKEN;
  return token && token.length >= 32 ? token : null;
}

export function sessionSecret(): string | null {
  const secret = process.env.SESSION_SECRET;
  return isUsableSecret(secret) ? secret : null;
}

export function dashboardPassword(): string | null {
  const password = process.env.DASHBOARD_PASSWORD;
  return password && password.length >= 12 ? password : null;
}

/**
 * Signs the test form's POST /webhooks/test-form. The dashboard never holds WEBHOOK_SECRET
 * (that one belongs to n8n) or OUTBOX_SECRET.
 */
export function testFormSecret(): string | null {
  const secret = process.env.TEST_FORM_SECRET;
  return secret && secret.length >= MIN_WEBHOOK_SECRET_CHARS ? secret : null;
}

/**
 * The dashboard's own DEMO_MODE flag. On its own it only turns on the demo banner: the sign-in
 * page shows the password, and any copy claims demo safeguards, only when the API confirms
 * demo mode too (lib/demo-copy.ts `demoPasswordToShow`, D-49), because the API is what
 * enforces them.
 */
export function webDemoFlag(): boolean {
  return process.env.DEMO_MODE === "true";
}

/**
 * How many reverse proxies we run in front of the dashboard, each appending the address it
 * saw to X-Forwarded-For (0 = none: the header is ignored). See lib/client-address.ts.
 */
export function trustedProxyHops(): number {
  return parseTrustedHops(process.env.TRUSTED_PROXY_HOPS);
}
