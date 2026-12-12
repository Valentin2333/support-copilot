"use client";

import { useId, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Field, TextArea } from "@/components/ui/fields";
import { Notice } from "@/components/ui/notice";
import { APPROVAL_REASON, reasonExplanation } from "@/lib/labels";
import type { ApprovalReason, OrderSnapshot } from "@/lib/schemas";
import { MoneyFacts } from "./approval-slip";

/** Dialogs of DESIGN 15.6. Each keeps its input when a save fails (the error shows inside). */

export function QuickApproveDialog({
  open,
  onClose,
  onConfirm,
  busy,
  recipient,
  testTicket,
  error,
}: {
  open: boolean;
  onClose: () => void;
  onConfirm: () => void;
  busy: boolean;
  recipient: string;
  testTicket: boolean;
  error: string | null;
}) {
  const confirmRef = useRef<HTMLButtonElement>(null);
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={testTicket ? "Approve this reply?" : "Approve and send this reply?"}
      initialFocus={confirmRef}
      testId="quick-approve-dialog"
      onSubmitShortcut={onConfirm}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button ref={confirmRef} variant="primary" loading={busy} onClick={onConfirm}>
            {testTicket ? "Approve" : "Approve and send"}
          </Button>
        </>
      }
    >
      <p className="text-fg wrap-anywhere">To: {recipient}</p>
      <p>
        {testTicket
          ? "Test ticket: nothing is emailed."
          : "The reply is queued and sent by the outbox."}
      </p>
      {error ? (
        <Notice tone="danger" headingLevel={null} alert>
          {error}
        </Notice>
      ) : null}
    </Dialog>
  );
}

/**
 * The money dialog: every money reason, the order's money facts, an explicit instruction,
 * and, when the draft promises money, a required checkbox. Initial focus is the title, so
 * Enter never confirms by accident. One decision has one note (D-29): approving the draft
 * as is takes the note here; an edited reply already has its note in the editor, which is
 * shown read-only and is the only note sent.
 */
export function MoneyApproveDialog({
  open,
  onClose,
  onConfirm,
  busy,
  reasons,
  order,
  edited,
  editorNote = "",
  testTicket,
  thresholdPercent,
  error,
}: {
  open: boolean;
  onClose: () => void;
  onConfirm: (input: { note: string; promiseChecked: boolean }) => void;
  busy: boolean;
  reasons: ApprovalReason[];
  order: OrderSnapshot | null;
  edited: boolean;
  /** The note typed in the reply editor; shown read-only when `edited`. */
  editorNote?: string;
  testTicket: boolean;
  thresholdPercent: number;
  error: string | null;
}) {
  const [checked, setChecked] = useState(false);
  const [note, setNote] = useState("");
  const [attempted, setAttempted] = useState(false);
  const checkboxId = useId();
  const reasonId = useId();
  const moneyReasons = reasons.filter((reason) => APPROVAL_REASON[reason]?.group === "money");
  const needsCheck = reasons.includes("draft_promises_money");
  const blocked = needsCheck && !checked;
  const confirmLabel = edited ? "Send edited reply" : testTicket ? "Approve" : "Approve and send";

  function confirm() {
    if (blocked) {
      setAttempted(true);
      return;
    }
    onConfirm({ note: edited ? editorNote : note, promiseChecked: checked });
  }

  return (
    <Dialog
      open={open}
      onClose={() => {
        setAttempted(false);
        onClose();
      }}
      size="md"
      title="Approve a reply that involves money?"
      dirty={checked || (!edited && note.length > 0)}
      testId="money-approve-dialog"
      onSubmitShortcut={confirm}
      footer={
        <>
          {blocked ? (
            <p id={reasonId} className="mr-auto text-small text-fg-secondary">
              Tick the check above to continue.
            </p>
          ) : null}
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            loading={busy}
            disabled={blocked}
            aria-describedby={blocked ? reasonId : undefined}
            onClick={confirm}
          >
            {confirmLabel}
          </Button>
        </>
      }
    >
      {moneyReasons.length > 0 ? (
        <ul className="space-y-2">
          {moneyReasons.map((reason) => (
            <li key={reason}>
              <p className="font-medium text-fg">{APPROVAL_REASON[reason].label}</p>
              <p className="text-small">{reasonExplanation(reason, thresholdPercent)}</p>
            </li>
          ))}
        </ul>
      ) : (
        <p>This ticket was classified as a refund request.</p>
      )}
      {order ? <MoneyFacts order={order} /> : null}
      <p className="font-medium text-fg">
        Check that every amount and promise in the reply matches the order and the policy.
      </p>
      {needsCheck ? (
        <div className="flex items-start gap-3 rounded-md border border-money-line bg-money-bg px-3 py-3">
          <input
            id={checkboxId}
            type="checkbox"
            checked={checked}
            onChange={(event) => setChecked(event.target.checked)}
            aria-invalid={attempted && !checked ? true : undefined}
            className="mt-0.5 size-4 shrink-0 accent-accent pointer-coarse:size-6"
          />
          <label htmlFor={checkboxId} className="text-body text-fg">
            I have checked the promise of money in this reply and it is intended.
          </label>
        </div>
      ) : null}
      {edited ? (
        editorNote.trim() ? (
          <p className="plain-text text-body text-fg-secondary" data-testid="money-editor-note">
            Your note: {editorNote.trim()}
          </p>
        ) : null
      ) : (
        <Field id="money-note" label="Note for the record" optional>
          {(describedBy) => (
            <TextArea
              id="money-note"
              rows={2}
              maxLength={2000}
              value={note}
              onChange={(event) => setNote(event.target.value)}
              aria-describedby={describedBy}
            />
          )}
        </Field>
      )}
      {error ? (
        <Notice tone="danger" headingLevel={null} alert>
          {error}
        </Notice>
      ) : null}
    </Dialog>
  );
}

export function RejectDialog({
  open,
  onClose,
  onConfirm,
  busy,
  error,
}: {
  open: boolean;
  onClose: () => void;
  onConfirm: (reason: string) => void;
  busy: boolean;
  error: string | null;
}) {
  const [reason, setReason] = useState("");
  const reasonRef = useRef<HTMLTextAreaElement>(null);
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Reject this draft?"
      initialFocus={reasonRef}
      dirty={reason.length > 0}
      testId="reject-dialog"
      onSubmitShortcut={() => onConfirm(reason)}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="danger" loading={busy} onClick={() => onConfirm(reason)}>
            Reject draft
          </Button>
        </>
      }
    >
      <p>
        No reply will be sent. If the customer still needs an answer, write to them from your
        mailbox.
      </p>
      <Field id="reject-reason" label="Reason" optional helper="Saved with the ticket.">
        {(describedBy) => (
          <TextArea
            ref={reasonRef}
            id="reject-reason"
            rows={3}
            maxLength={2000}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            aria-describedby={describedBy}
          />
        )}
      </Field>
      {error ? (
        <Notice tone="danger" headingLevel={null} alert>
          {error}
        </Notice>
      ) : null}
    </Dialog>
  );
}

export function RetryStuckDialog({
  open,
  onClose,
  onConfirm,
  busy,
  error,
}: {
  open: boolean;
  onClose: () => void;
  onConfirm: () => void;
  busy: boolean;
  error: string | null;
}) {
  const cancelRef = useRef<HTMLButtonElement>(null);
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Retry a reply that may have been sent?"
      initialFocus={cancelRef}
      testId="retry-stuck-dialog"
      footer={
        <>
          <Button ref={cancelRef} onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={busy} onClick={onConfirm}>
            Retry sending
          </Button>
        </>
      }
    >
      <p>
        Sending started more than 15 minutes ago and never finished. The customer may already have
        this reply; retrying can send it twice.
      </p>
      {error ? (
        <Notice tone="danger" headingLevel={null} alert>
          {error}
        </Notice>
      ) : null}
    </Dialog>
  );
}

export function DiscardEditsDialog({
  open,
  onKeep,
  onDiscard,
}: {
  open: boolean;
  onKeep: () => void;
  onDiscard: () => void;
}) {
  const keepRef = useRef<HTMLButtonElement>(null);
  return (
    <Dialog
      open={open}
      onClose={onKeep}
      title="Discard your edits?"
      initialFocus={keepRef}
      testId="discard-dialog"
      footer={
        <>
          <Button ref={keepRef} onClick={onKeep}>
            Keep editing
          </Button>
          <Button variant="danger" onClick={onDiscard}>
            Discard
          </Button>
        </>
      }
    >
      <p>Your changes to the reply will be lost.</p>
    </Dialog>
  );
}
