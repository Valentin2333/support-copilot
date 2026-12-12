"use server";

import { createHash, timingSafeEqual } from "node:crypto";
import { redirect } from "next/navigation";
import { z } from "zod";
import { checkDisplayName, safeNextPath } from "@/lib/display-name";
import { dashboardPassword, sessionSecret } from "@/lib/server/env";
import { signInGate } from "@/lib/server/limits";
import { startSession } from "@/lib/server/session";

export type SignInState = {
  name: string;
  errors: { name?: string; password?: string };
  notice?: "rate_limited" | "not_configured";
  retryAfterS?: number;
};

const form = z.object({
  name: z.string().max(1000),
  password: z.string().max(1000),
  next: z.string().max(2000).optional(),
});

/** Same time whatever the guess: both sides are hashed first, then compared in constant time. */
function passwordMatches(expected: string, given: string): boolean {
  const a = createHash("sha256").update(expected, "utf8").digest();
  const b = createHash("sha256").update(given, "utf8").digest();
  return timingSafeEqual(a, b);
}

export async function signIn(_previous: SignInState, formData: FormData): Promise<SignInState> {
  const parsed = form.safeParse({
    name: formData.get("name") ?? "",
    password: formData.get("password") ?? "",
    next: formData.get("next") ?? undefined,
  });
  if (!parsed.success) return { name: "", errors: { name: "Enter your name." } };
  const { name: rawName, password, next } = parsed.data;

  const expected = dashboardPassword();
  if (!expected || !sessionSecret()) return { name: rawName, errors: {}, notice: "not_configured" };

  // Only wrong passwords count against the budget. Check, compare and record run with no
  // await in between, so parallel guesses cannot slip past the check together.
  const gate = await signInGate();
  const limit = gate.check();
  if (!limit.ok)
    return { name: rawName, errors: {}, notice: "rate_limited", retryAfterS: limit.retryAfterS };

  const name = checkDisplayName(rawName);
  const errors: SignInState["errors"] = {};
  if (!name.ok) errors.name = name.message;
  if (!password) errors.password = "Enter the team password.";
  else if (!passwordMatches(expected, password)) {
    gate.recordFailure();
    errors.password = "That password is not right. Check it with your team lead.";
  }
  if (!name.ok || errors.password) return { name: rawName, errors };

  await startSession(name.name);
  redirect(safeNextPath(next));
}
