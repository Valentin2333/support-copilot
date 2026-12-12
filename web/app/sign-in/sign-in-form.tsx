"use client";

import { Eye, EyeSlash } from "@phosphor-icons/react/ssr";
import { useActionState, useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Field, TextInput } from "@/components/ui/fields";
import { Notice } from "@/components/ui/notice";
import { Tooltip } from "@/components/ui/tooltip";
import { MAX_NAME_CHARS } from "@/lib/display-name";
import { clearReplyDraftsInThisTab } from "@/lib/reply-drafts";
import { type SignInState, signIn } from "./actions";

const INITIAL: SignInState = { name: "", errors: {} };

export function SignInForm({ next }: { next: string }) {
  const [state, action, pending] = useActionState(signIn, INITIAL);
  const [showPassword, setShowPassword] = useState(false);
  const nameRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);

  // A session may have ended with an unsent reply edit in this tab: it is not for the next
  // person who signs in here.
  useEffect(() => clearReplyDraftsInThisTab(), []);

  // After a failed attempt, focus the first field with an error (DESIGN 15.3, 21.1).
  useEffect(() => {
    if (state.errors.name) nameRef.current?.focus();
    else if (state.errors.password) {
      passwordRef.current?.focus();
      passwordRef.current?.select();
    }
  }, [state]);

  return (
    <form action={action} noValidate className="space-y-4">
      <input type="hidden" name="next" value={next} />
      {state.notice === "rate_limited" ? (
        <Notice tone="attention" headingLevel={null} alert>
          Too many attempts. Wait a minute and try again.
        </Notice>
      ) : null}
      {state.notice === "not_configured" ? (
        <Notice tone="danger" headingLevel={null} alert>
          Sign-in is not set up on this server. Ask the person who runs it.
        </Notice>
      ) : null}
      <Field
        id="name"
        label="Your name"
        helper="Shown on the decisions you make. Up to 80 characters."
        error={state.errors.name}
      >
        {(describedBy) => (
          <TextInput
            ref={nameRef}
            id="name"
            name="name"
            autoComplete="name"
            required
            maxLength={MAX_NAME_CHARS}
            defaultValue={state.name}
            key={`name-${state.name}`}
            inputSize="lg"
            aria-invalid={state.errors.name ? true : undefined}
            aria-describedby={describedBy}
          />
        )}
      </Field>
      <Field id="password" label="Team password" error={state.errors.password}>
        {(describedBy) => (
          <div className="flex gap-2">
            <TextInput
              ref={passwordRef}
              id="password"
              name="password"
              type={showPassword ? "text" : "password"}
              autoComplete="current-password"
              required
              inputSize="lg"
              aria-invalid={state.errors.password ? true : undefined}
              aria-describedby={describedBy}
            />
            <Tooltip content="Show password">
              <Button
                size="lg"
                aria-pressed={showPassword}
                aria-label="Show password"
                onClick={() => setShowPassword((value) => !value)}
                icon={
                  showPassword ? (
                    <EyeSlash size={16} aria-hidden="true" />
                  ) : (
                    <Eye size={16} aria-hidden="true" />
                  )
                }
              />
            </Tooltip>
          </div>
        )}
      </Field>
      <Button type="submit" variant="primary" size="lg" loading={pending} className="w-full">
        Sign in
      </Button>
    </form>
  );
}
