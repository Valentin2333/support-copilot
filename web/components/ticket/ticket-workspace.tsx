"use client";

import { ArrowClockwise } from "@phosphor-icons/react/ssr";
import { usePathname, useRouter } from "next/navigation";
import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import {
  decideTicket,
  reprocessTicket,
  retryReply,
} from "@/app/(app)/(queue)/tickets/[id]/actions";
import { useOptionalQueue } from "@/components/queue/queue-context";
import { notifyTicketsChanged } from "@/components/shell/events";
import { setFocusIntent } from "@/components/shell/focus-intent";
import { useShortcut } from "@/components/shell/shortcuts";
import { useAnnounce } from "@/components/shell/status-region";
import { useToast } from "@/components/shell/toasts";
import { useLeaveGuard } from "@/components/shell/use-leave-guard";
import { Button } from "@/components/ui/button";
import { Disclosure } from "@/components/ui/disclosure";
import { LocalTime } from "@/components/ui/local-time";
import { Notice } from "@/components/ui/notice";
import { SkeletonBlock, SkeletonRegion } from "@/components/ui/skeleton";
import { type ActionFailure, decisionErrorCopy, reprocessErrorCopy } from "@/lib/action-result";
import { toPercent } from "@/lib/confidence";
import { formatDuration, withFullStop } from "@/lib/format";
import { isMoneyRelated, isSecurityFlagged, isTestSource, TICKET_STATUS } from "@/lib/labels";
import { isTakingLong } from "@/lib/processing";
import { replyDraftKey } from "@/lib/reply-drafts";
import { replyPresentation } from "@/lib/reply-heading";
import type { OrderSnapshot, Ticket } from "@/lib/schemas";
import { useMedia, WIDE } from "@/lib/use-media";
import { useNow } from "@/lib/use-now";
import { Analysis } from "./analysis";
import { ApprovalSlip } from "./approval-slip";
import { Citations } from "./citations";
import { CustomerEmail } from "./customer-email";
import { DecisionBar } from "./decision-bar";
import {
  DiscardEditsDialog,
  MoneyApproveDialog,
  QuickApproveDialog,
  RejectDialog,
  RetryStuckDialog,
} from "./decision-dialogs";
import { DecisionRecord } from "./decision-record";
import { DeliverySection } from "./delivery";
import { OrderSection } from "./order-section";
import { ReplyEditor, ReplyView } from "./reply-section";
import { TicketHeader } from "./ticket-header";
import { AgentSteps, CostAndUsage } from "./usage";

type DialogName = "quick" | "money" | "reject" | "retry-stuck" | "discard" | null;

const SPLIT_PX = 960; // --container-split

/**
 * The ticket detail (DESIGN 21.3): sections in a fixed order, one column below a 960 px
 * container and two (main + evidence rail) above it, the approval slip, the decision bar
 * and the decision dialogs. A money-related reply can only be approved through the money
 * dialog; the Server Action checks that again, and the API refuses to send anything a person
 * has not approved.
 */
export function TicketWorkspace({
  ticket,
  order,
  snapshotPresent,
  threshold,
}: {
  ticket: Ticket;
  order: OrderSnapshot | null;
  snapshotPresent: boolean;
  threshold: number;
}) {
  const router = useRouter();
  const pathname = usePathname();
  const queue = useOptionalQueue();
  const announce = useAnnounce();
  const toast = useToast();
  const wide = useMedia(WIDE);
  const now = useNow();

  const awaiting = ticket.status === "awaiting_approval";
  const working = ticket.status === "received" || ticket.status === "processing";
  const money = isMoneyRelated(ticket);
  const testTicket = isTestSource(ticket.source);
  const thresholdPercent = toPercent(threshold);

  const [editing, setEditing] = useState(false);
  const [editText, setEditText] = useState(ticket.draft_reply ?? "");
  const [editNote, setEditNote] = useState("");
  const [editError, setEditError] = useState<string | null>(null);
  const [dialog, setDialog] = useState<DialogName>(null);
  const [dialogError, setDialogError] = useState<string | null>(null);
  const [barError, setBarError] = useState<{ message: string; conflict: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const [justDecided, setJustDecided] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [deliveryError, setDeliveryError] = useState<string | null>(null);
  const [reprocessing, setReprocessing] = useState(false);
  const [reprocessMessage, setReprocessMessage] = useState<string | null>(null);
  const pendingNavigation = useRef<(() => void) | null>(null);
  const editorRef = useRef<HTMLTextAreaElement>(null);
  const articleRef = useRef<HTMLElement>(null);
  const split = useContainerWidth(articleRef) >= SPLIT_PX;

  const dirty = editing && (editText !== (ticket.draft_reply ?? "") || editNote.trim() !== "");

  // --- polling while the agent works (DESIGN 20.1) ---------------------------------------
  const previousStatus = useRef(ticket.status);
  useEffect(() => {
    if (previousStatus.current !== ticket.status) {
      const was = previousStatus.current;
      previousStatus.current = ticket.status;
      if (was === "processing" || was === "received") {
        announce(`Ticket processed: ${TICKET_STATUS[ticket.status].label.toLowerCase()}.`);
        queue?.updateItem({ id: ticket.id, status: ticket.status });
      }
    }
  }, [ticket.status, ticket.id, announce, queue]);

  const createdMs = Date.parse(ticket.created_at);
  const stuck = working && isTakingLong(createdMs, now);

  useEffect(() => {
    if (!working) return;
    const started = Date.now();
    let timer: number;
    const delay = () => {
      if (isTakingLong(createdMs, Date.now())) return 30_000;
      return Date.now() - started < 60_000 ? 2_000 : 10_000;
    };
    const tick = () => {
      router.refresh();
      timer = window.setTimeout(tick, delay());
    };
    timer = window.setTimeout(tick, delay());
    return () => window.clearTimeout(timer);
  }, [working, router, createdMs]);

  // "Taking longer than usual" is announced once per ticket (DESIGN 20.1, D-34).
  const announcedStuck = useRef<string | null>(null);
  useEffect(() => {
    if (!stuck || announcedStuck.current === ticket.id) return;
    announcedStuck.current = ticket.id;
    announce("Taking longer than usual: the agent has not finished this ticket.");
  }, [stuck, ticket.id, announce]);

  // --- unsaved edits: tab close and in-app links (DESIGN 15.3) ----------------------------
  useEffect(() => {
    if (!editing) return;
    window.sessionStorage.setItem(replyDraftKey(ticket.id), editText);
  }, [editing, editText, ticket.id]);

  useLeaveGuard(dirty, (proceed) => {
    pendingNavigation.current = proceed;
    setDialog("discard");
  });

  // Reset local state when another ticket is opened in the same pane.
  // biome-ignore lint/correctness/useExhaustiveDependencies: only on ticket change
  useEffect(() => {
    setEditing(false);
    setEditText(ticket.draft_reply ?? "");
    setEditNote("");
    setDialog(null);
    setBarError(null);
    setDialogError(null);
    setJustDecided(false);
    setDeliveryError(null);
    setReprocessMessage(null);
  }, [ticket.id]);

  // --- decisions ---------------------------------------------------------------------------
  const startEdit = useCallback(() => {
    const saved = window.sessionStorage.getItem(replyDraftKey(ticket.id));
    setEditText(saved ?? ticket.draft_reply ?? "");
    setEditError(null);
    setEditing(true);
    window.requestAnimationFrame(() => editorRef.current?.focus());
  }, [ticket.id, ticket.draft_reply]);

  const leaveEdit = useCallback(
    (force = false) => {
      if (dirty && !force) {
        pendingNavigation.current = null;
        setDialog("discard");
        return;
      }
      window.sessionStorage.removeItem(replyDraftKey(ticket.id));
      setEditing(false);
      setEditText(ticket.draft_reply ?? "");
      setEditNote("");
      setEditError(null);
    },
    [dirty, ticket.id, ticket.draft_reply],
  );

  async function submit(input: {
    action: "approve" | "edit" | "reject";
    note?: string;
    moneyConfirmed?: boolean;
    promiseChecked?: boolean;
    inDialog: boolean;
  }) {
    if (busy) return;
    if (input.action === "edit" && !editText.trim()) {
      setEditError("Write a reply before sending, or cancel the edit.");
      editorRef.current?.focus();
      return;
    }
    setBusy(true);
    setDialogError(null);
    setBarError(null);
    const result = await decideTicket({
      ticketId: ticket.id,
      action: input.action,
      replyText: input.action === "edit" ? editText : undefined,
      note: input.note?.trim() || undefined,
      moneyConfirmed: input.moneyConfirmed ?? false,
      promiseChecked: input.promiseChecked ?? false,
    }).catch((): ActionFailure => ({ ok: false, kind: "unreachable" }));
    setBusy(false);

    if (result.ok) {
      window.sessionStorage.removeItem(replyDraftKey(ticket.id));
      setEditing(false);
      setDialog(null);
      setJustDecided(true);
      queue?.updateItem(result.ticket);
      notifyTicketsChanged();
      toast({
        tone: input.action === "reject" ? "neutral" : "success",
        message:
          input.action === "reject"
            ? "Draft rejected. No reply will be sent."
            : testTicket
              ? "Approved. Test ticket, nothing was emailed."
              : "Approved. The reply is queued for sending.",
      });
      return;
    }
    handleFailure(result, input.inDialog);
  }

  function handleFailure(failure: ActionFailure, inDialog: boolean) {
    if (failure.kind === "signed_out") {
      window.location.assign(`/sign-in?reason=expired&next=${encodeURIComponent(pathname)}`);
      return;
    }
    const message = decisionErrorCopy(failure);
    if (failure.kind === "conflict") {
      setDialog(null);
      setBarError({ message, conflict: true });
      return;
    }
    if (inDialog) setDialogError(message);
    else setBarError({ message, conflict: false });
  }

  function onPrimary() {
    setBarError(null);
    setDialogError(null);
    if (money) {
      setDialog("money");
      return;
    }
    // One click approves a non-money reply (DESIGN D-19); the keyboard always asks first.
    void submit({
      action: editing ? "edit" : "approve",
      note: editing ? editNote : undefined,
      inDialog: false,
    });
  }

  const openApproveDialog = () => {
    setDialogError(null);
    setDialog(money ? "money" : "quick");
  };
  const openReject = () => {
    setDialogError(null);
    setDialog("reject");
  };

  useShortcut("a", openApproveDialog, awaiting && !editing && dialog === null);
  useShortcut("e", startEdit, awaiting && !editing && dialog === null);
  useShortcut("r", openReject, awaiting && dialog === null);
  useShortcut(
    "Escape",
    () => {
      if (editing) leaveEdit();
      else if (!wide) {
        setFocusIntent("heading");
        router.push(`/inbox${queue?.query ?? ""}`);
      }
    },
    dialog === null,
  );

  // --- delivery and reprocessing ------------------------------------------------------------
  async function retry(stuck: boolean, confirmed = false) {
    if (stuck && !confirmed) {
      setDialogError(null);
      setDialog("retry-stuck");
      return;
    }
    setRetrying(true);
    setDeliveryError(null);
    setDialogError(null);
    const result = await retryReply({ ticketId: ticket.id }).catch(
      (): ActionFailure => ({ ok: false, kind: "unreachable" }),
    );
    setRetrying(false);
    if (result.ok) {
      setDialog(null);
      queue?.updateItem(result.ticket);
      notifyTicketsChanged();
      toast({ tone: "success", message: "Reply queued again." });
      return;
    }
    if (result.kind === "signed_out") {
      window.location.assign(`/sign-in?reason=expired&next=${encodeURIComponent(pathname)}`);
      return;
    }
    const message =
      result.kind === "conflict"
        ? `The reply cannot be retried now${result.detail ? `: ${result.detail}` : ""}. Reload to see its current state.`
        : result.kind === "rate_limited"
          ? decisionErrorCopy(result)
          : "The retry could not be saved. Nothing was sent. Try again.";
    if (stuck) setDialogError(message);
    else setDeliveryError(message);
  }

  async function reprocess() {
    setReprocessing(true);
    setReprocessMessage(null);
    const result = await reprocessTicket({ ticketId: ticket.id }).catch(
      (): ActionFailure => ({ ok: false, kind: "unreachable" }),
    );
    setReprocessing(false);
    if (result.ok) {
      notifyTicketsChanged();
      toast({
        tone: "info",
        message: "Ticket sent back to the agent. It is processed again in a few seconds.",
      });
      router.refresh();
      return;
    }
    setReprocessMessage(reprocessErrorCopy(result));
  }

  // --- sections ----------------------------------------------------------------------------
  const nextTicket = queue?.nextNeedingApproval(ticket.id) ?? null;
  const decidedTop = !awaiting && !working && ticket.status !== "failed";
  const slipOrRecord = awaiting ? (
    <ApprovalSlip ticket={ticket} order={order} thresholdPercent={thresholdPercent} />
  ) : decidedTop ? (
    <div className="space-y-3">
      <DecisionRecord
        ticket={ticket}
        nextHref={nextTicket && queue ? queue.ticketHref(nextTicket.id) : null}
        focusNext={justDecided}
      />
      {ticket.approval_reasons.length > 0 ? (
        <Disclosure summary="Why this needed approval" buttonClassName="text-small text-fg-accent">
          <ApprovalSlip
            ticket={ticket}
            order={order}
            thresholdPercent={thresholdPercent}
            headingLevel={3}
            title={null}
          />
        </Disclosure>
      ) : null}
    </div>
  ) : null;

  const failedNotice =
    ticket.status === "failed" ? (
      <FailedNotice
        ticket={ticket}
        reprocessing={reprocessing}
        message={reprocessMessage}
        onReprocess={reprocess}
      />
    ) : null;

  const processingNotice = stuck ? (
    <Notice tone="attention" title="Taking longer than usual" headingLevel={null}>
      The agent has not finished after {formatDuration((now - createdMs) / 1000)}. It may not be
      running. An operator can process waiting tickets with{" "}
      <code className="font-mono text-small">process_pending</code>.
    </Notice>
  ) : working ? (
    <Notice tone="info" headingLevel={null} icon="CircleNotch">
      The agent is working on this ticket: classifying it, looking up the order and drafting a reply
      with cited policies. This usually takes a few seconds.
    </Notice>
  ) : null;

  const email = (
    <CustomerEmail
      name={ticket.customer_name}
      email={ticket.customer_email}
      body={ticket.body}
      untrusted={isSecurityFlagged(ticket)}
    />
  );

  const analysis = working ? (
    <SectionSkeleton label="Loading the AI analysis" />
  ) : (
    <Analysis
      category={ticket.category}
      confidence={ticket.confidence}
      intent={ticket.intent}
      decisionSummary={ticket.decision_summary}
      threshold={threshold}
    />
  );

  const orderSection = working ? (
    <SectionSkeleton label="Loading the order" />
  ) : (
    <OrderSection
      order={order}
      snapshotPresent={snapshotPresent}
      lookup={ticket.order_lookup}
      orderNumber={ticket.order_number}
      deliveryOverdue={ticket.approval_reasons.includes("delivery_overdue")}
    />
  );

  const reply = working ? (
    <SectionSkeleton label="Loading the draft" />
  ) : editing ? (
    <ReplyEditor
      ref={editorRef}
      to={ticket.customer_email}
      subject={ticket.subject}
      text={editText}
      note={editNote}
      onText={(value) => {
        setEditText(value);
        if (editError) setEditError(null);
      }}
      onNote={setEditNote}
      onSubmitShortcut={onPrimary}
      onEscape={() => leaveEdit()}
      error={editError}
    />
  ) : (
    <ReplyView
      to={ticket.customer_email}
      subject={ticket.subject}
      presentation={replyPresentation(ticket)}
    />
  );

  const citations = working ? null : <Citations citations={ticket.citations} />;
  const delivery = working ? null : (
    <DeliverySection
      facts={ticket}
      now={now}
      onRetry={(stuck) => void retry(stuck)}
      retrying={retrying && dialog !== "retry-stuck"}
      error={deliveryError}
    />
  );
  const usage = <CostAndUsage usage={ticket.llm_usage} />;
  const steps = <AgentSteps calls={ticket.tool_calls} />;

  const barNotice = barError ? (
    <Notice
      tone="danger"
      headingLevel={null}
      alert
      action={
        barError.conflict ? (
          <Button
            size="sm"
            icon={<ArrowClockwise size={16} aria-hidden="true" />}
            onClick={() => {
              setBarError(null);
              router.refresh();
            }}
          >
            Reload
          </Button>
        ) : null
      }
    >
      {barError.message}
    </Notice>
  ) : null;

  return (
    <>
      <article
        ref={articleRef}
        aria-labelledby="ticket-subject"
        data-testid="ticket-detail"
        data-status={ticket.status}
        className="px-4 py-6 md:px-6 xl:px-8"
      >
        {split ? (
          <div className="flex items-start gap-8">
            <div className="min-w-0 max-w-reading flex-1 space-y-6">
              <TicketHeader ticket={ticket} />
              {failedNotice}
              {processingNotice}
              {slipOrRecord}
              {email}
              {reply}
              {delivery}
            </div>
            <aside
              aria-label="Evidence"
              className="w-rail shrink-0 space-y-6 border-line border-l pl-6"
            >
              {analysis}
              {orderSection}
              {citations}
              {usage}
              {steps}
            </aside>
          </div>
        ) : (
          <div className="mx-auto max-w-reading space-y-6 lg:mx-0 xl:mx-auto">
            <TicketHeader ticket={ticket} />
            {failedNotice}
            {processingNotice}
            {slipOrRecord}
            {email}
            {analysis}
            {orderSection}
            {reply}
            {citations}
            {delivery}
            {usage}
            {steps}
          </div>
        )}
        {barNotice ? <div className="mx-auto mt-6 max-w-reading">{barNotice}</div> : null}
      </article>

      {awaiting ? (
        <DecisionBar
          editing={editing}
          money={money}
          testTicket={testTicket}
          busy={busy && dialog === null}
          onPrimary={onPrimary}
          onEdit={startEdit}
          onCancelEdit={() => leaveEdit()}
          onReject={openReject}
        />
      ) : null}

      {awaiting ? (
        <>
          <QuickApproveDialog
            open={dialog === "quick"}
            onClose={() => setDialog(null)}
            onConfirm={() => void submit({ action: "approve", inDialog: true })}
            busy={busy}
            recipient={ticket.customer_email}
            testTicket={testTicket}
            error={dialog === "quick" ? dialogError : null}
          />
          <MoneyApproveDialog
            key={`${ticket.id}-${editing}`}
            open={dialog === "money"}
            onClose={() => setDialog(null)}
            onConfirm={({ note, promiseChecked }) =>
              void submit({
                action: editing ? "edit" : "approve",
                // One decision, one note (D-29): the dialog passes the editor's note when editing.
                note,
                moneyConfirmed: true,
                promiseChecked,
                inDialog: true,
              })
            }
            busy={busy}
            reasons={ticket.approval_reasons}
            order={order}
            edited={editing}
            editorNote={editNote}
            testTicket={testTicket}
            thresholdPercent={thresholdPercent}
            error={dialog === "money" ? dialogError : null}
          />
          <RejectDialog
            key={`${ticket.id}-reject`}
            open={dialog === "reject"}
            onClose={() => setDialog(null)}
            onConfirm={(reason) => void submit({ action: "reject", note: reason, inDialog: true })}
            busy={busy}
            error={dialog === "reject" ? dialogError : null}
          />
        </>
      ) : null}
      <RetryStuckDialog
        open={dialog === "retry-stuck"}
        onClose={() => setDialog(null)}
        onConfirm={() => void retry(true, true)}
        busy={retrying}
        error={dialog === "retry-stuck" ? dialogError : null}
      />
      <DiscardEditsDialog
        open={dialog === "discard"}
        onKeep={() => {
          pendingNavigation.current = null;
          setDialog(null);
          window.requestAnimationFrame(() => editorRef.current?.focus());
        }}
        onDiscard={() => {
          const navigate = pendingNavigation.current;
          pendingNavigation.current = null;
          setDialog(null);
          leaveEdit(true);
          navigate?.();
        }}
      />
    </>
  );
}

function FailedNotice({
  ticket,
  reprocessing,
  message,
  onReprocess,
}: {
  ticket: Ticket;
  reprocessing: boolean;
  message: string | null;
  onReprocess: () => void;
}) {
  const canReprocess = ticket.source === "n8n" || ticket.source === "test_form";
  return (
    <Notice
      tone="danger"
      title="Processing failed"
      action={
        canReprocess ? (
          <Button
            size="sm"
            loading={reprocessing}
            icon={<ArrowClockwise size={16} aria-hidden="true" />}
            onClick={onReprocess}
          >
            Reprocess ticket
          </Button>
        ) : null
      }
    >
      <p className="plain-text">
        {ticket.error ? withFullStop(ticket.error) : "The agent stopped before it finished."}
      </p>
      {canReprocess ? (
        <p>Reprocessing runs the agent again on this email, with the API&rsquo;s model.</p>
      ) : (
        <p>
          An operator can reprocess failed tickets with{" "}
          <code className="font-mono text-small">process_pending --include-failed</code>.
        </p>
      )}
      {ticket.reprocessed_by && ticket.reprocessed_at ? (
        <p className="text-small">
          Sent back to the agent by {ticket.reprocessed_by},{" "}
          <LocalTime iso={ticket.reprocessed_at} />.
        </p>
      ) : null}
      {message ? (
        <p role="alert" className="font-medium text-danger-fg">
          {message}
        </p>
      ) : null}
    </Notice>
  );
}

function SectionSkeleton({ label }: { label: string }): ReactNode {
  return (
    <SkeletonRegion label={label} className="space-y-3">
      <SkeletonBlock className="h-5 w-1/3" />
      <SkeletonBlock className="h-4 w-full" />
      <SkeletonBlock className="h-4 w-2/3" />
    </SkeletonRegion>
  );
}

function useContainerWidth(ref: React.RefObject<HTMLElement | null>): number {
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setWidth(entry.contentRect.width);
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [ref]);
  return width;
}
