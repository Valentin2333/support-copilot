"use client";

import { PaperPlaneTilt } from "@phosphor-icons/react/ssr";
import { useRouter } from "next/navigation";
import { useRef, useState, useTransition } from "react";
import { createTestEmail } from "@/app/(app)/test-email/actions";
import { notifyTicketsChanged } from "@/components/shell/events";
import { setFocusIntent } from "@/components/shell/focus-intent";
import { useToast } from "@/components/shell/toasts";
import { useLeaveGuard } from "@/components/shell/use-leave-guard";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, TextArea, TextInput } from "@/components/ui/fields";
import { Notice } from "@/components/ui/notice";
import { formatNumber } from "@/lib/format";
import {
  EMPTY_VALUES,
  EXAMPLES,
  FIELD_ORDER,
  type FieldErrors,
  LIMITS,
  type TestEmailField,
  type TestEmailResult,
  type TestEmailValues,
  validateTestEmail,
} from "@/lib/test-email";

const LABELS: Record<TestEmailField, string> = {
  from_email: "Customer email",
  from_name: "Customer name",
  subject: "Subject",
  text: "Message",
};

const fieldId = (field: TestEmailField) => `test-email-${field}`;

/** The test email form (DESIGN 21.7, 15.3). */
export function TestEmailForm() {
  const router = useRouter();
  const showToast = useToast();
  const [values, setValues] = useState<TestEmailValues>(EMPTY_VALUES);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [summary, setSummary] = useState<TestEmailField[]>([]);
  const [notice, setNotice] = useState<Extract<TestEmailResult, { ok: false }>["notice"]>(null);
  const [pending, startTransition] = useTransition();
  const [replacing, setReplacing] = useState<(typeof EXAMPLES)[number] | null>(null);
  const [leaving, setLeaving] = useState<(() => void) | null>(null);
  const submitted = useRef(false);
  const summaryRef = useRef<HTMLDivElement>(null);
  const noticeRef = useRef<HTMLDivElement>(null);
  const keepRef = useRef<HTMLButtonElement>(null);
  const stayRef = useRef<HTMLButtonElement>(null);

  const dirty = !submitted.current && Object.values(values).some((value) => value.trim() !== "");
  useLeaveGuard(dirty, (proceed) => setLeaving(() => proceed));

  // Validation timing (DESIGN 15.3, D-37): nothing is checked on blur before the first submit,
  // so no error line can appear and push the submit button away from the pointer. Every
  // submit checks every field. After the first submit, a field re-checks on blur and its
  // error clears as soon as the input is valid.
  const attempted = useRef(false);

  function fieldError(field: TestEmailField, next: TestEmailValues): string | undefined {
    const result = validateTestEmail(next);
    return result.ok ? undefined : result.errors[field];
  }

  function update(field: TestEmailField, value: string) {
    const next = { ...values, [field]: value };
    setValues(next);
    if (errors[field] && !fieldError(field, next)) {
      setErrors((current) => ({ ...current, [field]: undefined }));
    }
  }

  function recheck(field: TestEmailField) {
    if (!attempted.current) return;
    setErrors((current) => ({ ...current, [field]: fieldError(field, values) }));
  }

  function showErrors(next: FieldErrors) {
    setErrors(next);
    const invalid = FIELD_ORDER.filter((field) => next[field]);
    setSummary(invalid.length > 1 ? invalid : []);
    window.requestAnimationFrame(() => {
      if (invalid.length > 1) summaryRef.current?.focus();
      else if (invalid[0]) document.getElementById(fieldId(invalid[0]))?.focus();
    });
  }

  function fill(example: (typeof EXAMPLES)[number]) {
    setValues(example.values);
    setErrors({});
    setSummary([]);
    setNotice(null);
    setReplacing(null);
  }

  function chooseExample(example: (typeof EXAMPLES)[number]) {
    if (dirty) setReplacing(example);
    else fill(example);
  }

  function submit(event: React.FormEvent) {
    event.preventDefault();
    if (pending) return;
    setNotice(null);
    attempted.current = true;
    const checked = validateTestEmail(values);
    if (!checked.ok) {
      showErrors(checked.errors);
      return;
    }
    setSummary([]);
    startTransition(async () => {
      const result = await createTestEmail(values);
      if (result.ok) {
        submitted.current = true;
        showToast({
          tone: "success",
          message: result.created
            ? "Test ticket created."
            : "This test email already exists; opening its ticket.",
        });
        notifyTicketsChanged();
        setFocusIntent("heading");
        router.push(`/tickets/${result.ticketId}`);
        return;
      }
      if (Object.keys(result.fieldErrors).length > 0) showErrors(result.fieldErrors);
      if (result.notice) {
        setNotice(result.notice);
        window.requestAnimationFrame(() => noticeRef.current?.focus());
      }
    });
  }

  return (
    <div className="space-y-6">
      <section aria-labelledby="examples-heading" className="space-y-2">
        <h2 id="examples-heading" className="text-heading">
          Start from an example
        </h2>
        <p className="text-small text-fg-secondary">
          Examples fill the form with a seeded customer and order. They don't send anything.
        </p>
        <div className="flex flex-wrap gap-2">
          {EXAMPLES.map((example) => (
            <Button key={example.id} size="sm" onClick={() => chooseExample(example)}>
              {example.label}
            </Button>
          ))}
        </div>
      </section>

      <form
        noValidate
        onSubmit={submit}
        className="max-w-form space-y-4"
        aria-labelledby="form-heading"
        data-testid="test-email-form"
      >
        <div className="space-y-1">
          <h2 id="form-heading" className="text-heading">
            Email
          </h2>
          <p className="text-small text-fg-secondary">
            All fields are required unless marked (optional).
          </p>
        </div>

        {notice ? (
          <div ref={noticeRef} tabIndex={-1} data-testid="test-email-notice">
            <Notice tone={notice.tone} title={notice.title} alert headingLevel={3}>
              {notice.body}
            </Notice>
          </div>
        ) : null}

        {summary.some((field) => errors[field]) ? (
          <div ref={summaryRef} tabIndex={-1} data-testid="error-summary">
            <Notice tone="danger" title="There is a problem" headingLevel={3}>
              <ul className="list-disc space-y-1 pl-5">
                {summary
                  .filter((field) => errors[field])
                  .map((field) => (
                    <li key={field}>
                      <a
                        href={`#${fieldId(field)}`}
                        className="text-danger-fg underline underline-offset-2"
                      >
                        {LABELS[field]}: {errors[field]}
                      </a>
                    </li>
                  ))}
              </ul>
            </Notice>
          </div>
        ) : null}

        <Field
          id={fieldId("from_email")}
          label={LABELS.from_email}
          helper="Use any address; nothing is sent to it."
          error={errors.from_email}
        >
          {(describedBy) => (
            <TextInput
              id={fieldId("from_email")}
              name="from_email"
              type="email"
              inputMode="email"
              autoComplete="off"
              spellCheck={false}
              maxLength={LIMITS.email}
              value={values.from_email}
              onChange={(event) => update("from_email", event.target.value)}
              onBlur={() => recheck("from_email")}
              aria-invalid={errors.from_email ? true : undefined}
              aria-describedby={describedBy}
            />
          )}
        </Field>
        <Field id={fieldId("from_name")} label={LABELS.from_name} optional error={errors.from_name}>
          {(describedBy) => (
            <TextInput
              id={fieldId("from_name")}
              name="from_name"
              autoComplete="off"
              maxLength={LIMITS.name}
              value={values.from_name}
              onChange={(event) => update("from_name", event.target.value)}
              onBlur={() => recheck("from_name")}
              aria-invalid={errors.from_name ? true : undefined}
              aria-describedby={describedBy}
            />
          )}
        </Field>
        <Field id={fieldId("subject")} label={LABELS.subject} optional error={errors.subject}>
          {(describedBy) => (
            <TextInput
              id={fieldId("subject")}
              name="subject"
              autoComplete="off"
              maxLength={LIMITS.subject}
              value={values.subject}
              onChange={(event) => update("subject", event.target.value)}
              onBlur={() => recheck("subject")}
              aria-invalid={errors.subject ? true : undefined}
              aria-describedby={describedBy}
            />
          )}
        </Field>
        <Field
          id={fieldId("text")}
          label={LABELS.text}
          error={errors.text}
          trailingLabel={<CharacterCount count={values.text.length} limit={LIMITS.text} />}
        >
          {(describedBy) => (
            <TextArea
              id={fieldId("text")}
              name="text"
              rows={10}
              maxLength={LIMITS.text}
              value={values.text}
              onChange={(event) => update("text", event.target.value)}
              onBlur={() => recheck("text")}
              aria-invalid={errors.text ? true : undefined}
              aria-describedby={describedBy}
            />
          )}
        </Field>
        <Button
          type="submit"
          variant="primary"
          loading={pending}
          icon={<PaperPlaneTilt size={16} aria-hidden="true" />}
        >
          Create test ticket
        </Button>
      </form>

      <Dialog
        open={replacing !== null}
        onClose={() => setReplacing(null)}
        title="Replace your text?"
        initialFocus={keepRef}
        testId="replace-dialog"
        footer={
          <>
            <Button ref={keepRef} onClick={() => setReplacing(null)}>
              Keep my text
            </Button>
            <Button variant="primary" onClick={() => replacing && fill(replacing)}>
              Replace text
            </Button>
          </>
        }
      >
        <p>The example replaces what you have typed in the form.</p>
      </Dialog>
      <Dialog
        open={leaving !== null}
        onClose={() => setLeaving(null)}
        title="Leave without creating the ticket?"
        initialFocus={stayRef}
        testId="leave-dialog"
        footer={
          <>
            <Button ref={stayRef} onClick={() => setLeaving(null)}>
              Stay on this page
            </Button>
            <Button
              variant="danger"
              onClick={() => {
                const proceed = leaving;
                submitted.current = true;
                setLeaving(null);
                proceed?.();
              }}
            >
              Leave and discard
            </Button>
          </>
        }
      >
        <p>The text you typed in the test form will be lost.</p>
      </Dialog>
    </div>
  );
}

/** "1,204 / 20,000"; announced only within 10% of the limit (DESIGN 15.3). */
function CharacterCount({ count, limit }: { count: number; limit: number }) {
  const near = count >= limit * 0.9;
  return (
    <span
      className={`tabular text-small ${near ? "text-attention-fg" : "text-fg-tertiary"}`}
      aria-live={near ? "polite" : "off"}
    >
      {formatNumber(count)} / {formatNumber(limit)}
    </span>
  );
}
