"use client";

import { forwardRef } from "react";
import { CopyButton } from "@/components/ui/copy-button";
import { Disclosure } from "@/components/ui/disclosure";
import { Field, TextArea } from "@/components/ui/fields";
import { formatNumber } from "@/lib/format";
import type { ReplyPresentation } from "@/lib/reply-heading";
import { Section } from "./section";

export const MAX_REPLY_CHARS = 10_000;

/**
 * The AI draft, or the reply once decided (DESIGN 21.3 section 5, 16.5). Plain text only.
 * Heading, helper line and disclosure come from `replyPresentation` (status and
 * decision_action, D-32).
 */
export function ReplyView({
  to,
  subject,
  presentation,
}: {
  to: string;
  subject: string;
  presentation: ReplyPresentation;
}) {
  const { title, aiGenerated, helper, text, disclosure } = presentation;
  if (text === null) {
    return (
      <Section title={title} testId="reply">
        <p className="text-body text-fg-tertiary">No draft was written for this ticket.</p>
      </Section>
    );
  }
  return (
    <Section
      title={title}
      tag={aiGenerated ? "AI-generated" : undefined}
      testId="reply"
      actions={<CopyButton value={text} label="Copy reply" />}
    >
      {helper ? (
        <p data-testid="reply-helper" className="text-small text-fg-secondary wrap-anywhere">
          {helper}
        </p>
      ) : null}
      <ReplyCard to={to} subject={subject} text={text} />
      {disclosure ? (
        <Disclosure summary={disclosure.label} buttonClassName="text-small text-fg-accent">
          <ReplyCard to={to} subject={subject} text={disclosure.text} />
        </Disclosure>
      ) : null}
    </Section>
  );
}

function ReplyCard({ to, subject, text }: { to: string; subject: string; text: string }) {
  return (
    <div className="max-w-reading overflow-hidden rounded-lg border border-line bg-surface">
      <p className="border-line border-b px-4 py-2 text-small text-fg-secondary wrap-anywhere">
        To {to} · Re: {subject || "(no subject)"}
      </p>
      <div data-testid="reply-text" className="plain-text px-4 py-3 text-prose text-fg">
        {text}
      </div>
    </div>
  );
}

type EditorProps = {
  to: string;
  subject: string;
  text: string;
  note: string;
  onText: (value: string) => void;
  onNote: (value: string) => void;
  onSubmitShortcut: () => void;
  onEscape: () => void;
  error: string | null;
};

/** Edit mode: the draft in a textarea that grows up to 60% of the viewport (DESIGN 21.3). */
export const ReplyEditor = forwardRef<HTMLTextAreaElement, EditorProps>(function ReplyEditor(
  { to, subject, text, note, onText, onNote, onSubmitShortcut, onEscape, error },
  ref,
) {
  const near = text.length >= MAX_REPLY_CHARS * 0.9;
  return (
    <Section title="Edit reply" testId="reply-editor">
      <p className="text-small text-fg-secondary wrap-anywhere">
        To {to} · Re: {subject || "(no subject)"}
      </p>
      <Field
        id="reply-text"
        label="Reply"
        error={error}
        className="max-w-reading"
        trailingLabel={
          <span className="tabular text-small text-fg-tertiary" aria-live={near ? "polite" : "off"}>
            {formatNumber(text.length)} / {formatNumber(MAX_REPLY_CHARS)}
          </span>
        }
      >
        {(describedBy) => (
          <TextArea
            ref={ref}
            id="reply-text"
            rows={12}
            maxLength={MAX_REPLY_CHARS}
            value={text}
            onChange={(event) => onText(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
                event.preventDefault();
                onSubmitShortcut();
              }
              if (event.key === "Escape") {
                event.preventDefault();
                onEscape();
              }
            }}
            aria-describedby={describedBy}
            aria-invalid={error ? true : undefined}
            aria-keyshortcuts="Control+Enter"
            className="reply-editor"
          />
        )}
      </Field>
      <Field id="reply-note" label="Note for the record" optional className="max-w-reading">
        {(describedBy) => (
          <TextArea
            id="reply-note"
            rows={2}
            maxLength={2000}
            value={note}
            onChange={(event) => onNote(event.target.value)}
            aria-describedby={describedBy}
          />
        )}
      </Field>
    </Section>
  );
});
