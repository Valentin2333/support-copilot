import "server-only";
import { cookies, headers } from "next/headers";
import { redirect } from "next/navigation";
import {
  cookieShouldBeSecure,
  createSessionToken,
  SESSION_COOKIE,
  SESSION_MAX_AGE_S,
  type Session,
  verifySessionToken,
} from "@/lib/session-token";
import { sessionSecret } from "./env";

/**
 * The signed-in operator, or null. Checked again here even though proxy.ts checks first.
 * The cookie is read before anything else, so every page that asks is rendered per request
 * (never prerendered at build time, when SESSION_SECRET may be absent).
 */
export async function getSession(): Promise<Session | null> {
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  const secret = sessionSecret();
  if (!secret) return null;
  const result = await verifySessionToken(secret, token);
  return result.ok ? result.session : null;
}

/** For Server Components and Server Actions: the session, or a redirect to sign-in. */
export async function requireSession(): Promise<Session> {
  const session = await getSession();
  if (!session) redirect("/sign-in?reason=expired");
  return session;
}

export async function startSession(name: string): Promise<void> {
  const secret = sessionSecret();
  if (!secret) throw new Error("SESSION_SECRET is not configured");
  const token = await createSessionToken(secret, name);
  const headerList = await headers();
  (await cookies()).set(SESSION_COOKIE, token, {
    httpOnly: true,
    sameSite: "lax",
    secure: cookieShouldBeSecure(headerList.get("host"), headerList.get("x-forwarded-proto")),
    path: "/",
    maxAge: SESSION_MAX_AGE_S,
  });
}

export async function endSession(): Promise<void> {
  (await cookies()).delete(SESSION_COOKIE);
}
