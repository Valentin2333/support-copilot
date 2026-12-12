"""Ticket use cases: create, process with the agent, decide, read.

These are the functions other parts of the system call: the signed webhook
(app/intake) calls `create_ticket` (or, for the dashboard's test form,
`create_capped_ticket`, which enforces its spend caps), then `process_ticket` in the
background; the dashboard reads tickets and posts decisions through `decide_ticket`.

Approving a reply (automatically or by a person) also queues it for sending: the same
UPDATE sets `reply_status = 'pending'` (see `delivery_columns`), and the outbox
(app/outbox) hands it to n8n from there. With DEMO_MODE on, nothing is queued: the reply
is recorded as not sent, with the reason in `reply_error`.
"""

import asyncio
import logging
import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, get_args
from uuid import UUID

from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from app.agent.graph import AgentNodeError, AgentOutcome, NotAwaitingApproval, TicketAgent
from app.agent.schemas import FailureReason, HumanDecision, TicketInput
from app.config import Settings
from app.llm.call_log import ticket_scope
from app.tickets import repository
from app.tickets.models import (
    CreateTicketResult,
    FormUsage,
    NewTicket,
    Ticket,
    TicketCounts,
    TicketFilters,
    TicketOrder,
    TicketPage,
    TicketSource,
    TicketStatus,
)

logger = logging.getLogger(__name__)

POOL_TIMEOUT_SECONDS = 5.0
# `decided_by` when no person was involved. A person's decision stores the operator's
# display name, sent by the dashboard (app/auth/dashboard.py), which may never be this.
AUTO_DECIDER = "policy_gate"
# Tickets that arrive through the signed webhook. Only these are processed in the
# background, recovered on startup and handled by `process_pending`; demo and eval
# tickets are processed by whoever created them.
WEBHOOK_SOURCES: frozenset[TicketSource] = frozenset({"n8n", "test_form"})
# Replies are emailed only to customers who wrote in by email (n8n). Test-form replies are
# shown in the dashboard only; demo and eval tickets have made-up addresses. A database
# constraint agrees (migration 0005).
SENDABLE_SOURCES: frozenset[TicketSource] = frozenset({"n8n"})
# `reply_error` of an approved email reply that is not sent because DEMO_MODE is on.
DEMO_REPLY_NOT_SENT = "not emailed: the API runs in demo mode (DEMO_MODE), which sends no replies"
# The spend-cap windows of the test form (`create_capped_ticket`).
ONE_HOUR = timedelta(hours=1)
ONE_DAY = timedelta(days=1)


class TicketNotFound(LookupError):
    pass


class TicketNotAwaitingApproval(RuntimeError):
    """The ticket cannot take a decision: it is in another status, or was decided already."""

    def __init__(self, status: str, message: str | None = None) -> None:
        super().__init__(message or f"ticket is {status}, not awaiting approval")
        self.status = status


class TicketStateError(RuntimeError):
    """The ticket row and its agent run disagree in a way that cannot be repaired here."""


class ReprocessNotAllowed(RuntimeError):
    """Only a failed ticket that came in through the webhook can be run again."""


class FormTurnedOff(RuntimeError):
    """A test-form cap is 0: the test form is turned off."""


class FormSpendCapReached(RuntimeError):
    """The test form reached its hourly or daily cap; nothing was started."""

    def __init__(self, retry_after_s: int) -> None:
        super().__init__(f"the test form's limit is reached; retry in {retry_after_s} s")
        self.retry_after_s = retry_after_s


@dataclass(frozen=True)
class FormSpendCaps:
    """TEST_FORM_MAX_PER_HOUR and TEST_FORM_MAX_PER_DAY (see app/config.py): agent runs of
    test-form tickets, new or reprocessed, per rolling hour and per rolling 24 hours."""

    per_hour: int
    per_day: int

    @classmethod
    def from_settings(cls, settings: Settings) -> "FormSpendCaps":
        return cls(per_hour=settings.test_form_max_per_hour, per_day=settings.test_form_max_per_day)

    @property
    def turned_off(self) -> bool:
        return self.per_hour == 0 or self.per_day == 0


async def create_ticket(pool: AsyncConnectionPool, new: NewTicket) -> CreateTicketResult:
    """Store a ticket once per message_id. A repeat returns the existing ticket."""
    async with pool.connection(timeout=POOL_TIMEOUT_SECONDS) as conn:
        inserted = await repository.insert_ticket(conn, new)
        if inserted is not None:
            return CreateTicketResult(ticket=inserted, created=True)
        existing = await repository.get_ticket_by_message_id(conn, new.message_id)
    if existing is None:  # deleted between the two statements; practically impossible
        raise RuntimeError("a ticket with this message_id vanished between two statements")
    return CreateTicketResult(ticket=existing, created=False)


async def create_capped_ticket(
    pool: AsyncConnectionPool, new: NewTicket, caps: FormSpendCaps
) -> CreateTicketResult:
    """`create_ticket` for the dashboard's test form, within its spend caps.

    With a cap of 0, FormTurnedOff. A repeated message_id returns the existing ticket, as
    always, even at a cap: it creates nothing and starts no new agent run. Otherwise, at a
    cap, FormSpendCapReached is raised before anything is written. Submissions are
    serialised by an advisory lock held until the insert commits, so concurrent requests
    cannot overshoot a cap.
    """
    if caps.turned_off:
        raise FormTurnedOff
    async with pool.connection(timeout=POOL_TIMEOUT_SECONDS) as conn, conn.transaction():
        await repository.lock_capped_intake(conn)
        existing = await repository.get_ticket_by_message_id(conn, new.message_id)
        if existing is not None:
            return CreateTicketResult(ticket=existing, created=False)
        check_spend_caps(await repository.form_usage(conn), caps)
        inserted = await repository.insert_ticket(conn, new)
        if inserted is not None:
            await repository.record_form_run(conn, inserted.id)
            return CreateTicketResult(ticket=inserted, created=True)
        # Inserted meanwhile by an uncapped caller (n8n) with the same message_id.
        existing = await repository.get_ticket_by_message_id(conn, new.message_id)
    if existing is None:
        raise RuntimeError("a ticket with this message_id vanished between two statements")
    return CreateTicketResult(ticket=existing, created=False)


def check_spend_caps(usage: FormUsage, caps: FormSpendCaps) -> None:
    """Raise FormSpendCapReached if one more run would go over a cap. Retry-After is when
    the oldest counted run leaves the window: the soonest a slot can free up."""
    waits: list[int] = []
    if usage.last_hour >= caps.per_hour:
        waits.append(seconds_until_free(usage.oldest_last_hour, ONE_HOUR, usage.now))
    if usage.last_day >= caps.per_day:
        waits.append(seconds_until_free(usage.oldest_last_day, ONE_DAY, usage.now))
    if waits:
        raise FormSpendCapReached(max(waits))


def seconds_until_free(oldest: datetime | None, window: timedelta, now: datetime) -> int:
    """Whole seconds (at least 1) until `oldest` is older than `window`; the whole window
    if there is none (only possible with a cap of 0, which is refused earlier)."""
    if oldest is None:
        return int(window.total_seconds())
    return max(1, math.ceil((oldest + window - now).total_seconds()))


async def process_ticket(
    pool: AsyncConnectionPool, agent: TicketAgent, ticket_id: UUID, *, demo_mode: bool
) -> Ticket:
    """Run the agent on a new (or previously failed) ticket and store the result.
    `demo_mode` (DEMO_MODE): an auto-approved reply is recorded as not sent.

    A ticket in any other state is returned unchanged, so calling this twice is safe.
    On failure the ticket becomes 'failed' with a short, safe error and no reply.

    Cancellation (the API shutting down) at any point after the claim never leaves the
    ticket in 'processing': a result that is being saved is saved anyway (shielded), and
    otherwise the ticket goes back to 'received', so the next start picks it up again.
    """
    claimed: Ticket | None = None
    try:
        async with pool.connection(timeout=POOL_TIMEOUT_SECONDS) as conn:
            claimed = await repository.claim_for_processing(conn, ticket_id)
            if claimed is None:
                return await _require_ticket(conn, ticket_id)
        return await _run_agent(pool, agent, claimed, demo_mode=demo_mode)
    except asyncio.CancelledError:
        if claimed is not None:
            # Shielded: the release must finish even though this task is being cancelled.
            # If the claim itself was rolled back, the release finds nothing to do.
            await asyncio.shield(_release(pool, ticket_id))
        raise


async def _run_agent(
    pool: AsyncConnectionPool, agent: TicketAgent, claimed: Ticket, *, demo_mode: bool
) -> Ticket:
    ticket_id = claimed.id
    try:
        # Every LLM call of this run is logged against the ticket.
        with ticket_scope(str(ticket_id)):
            outcome = await agent.start(ticket_input(claimed))
    except AgentNodeError as error:
        return await asyncio.shield(
            _fail(pool, ticket_id, error.safe_message, error.failure_reason)
        )
    except Exception as error:
        logger.error(
            "Agent run for ticket %s failed outside a node: %s", ticket_id, type(error).__name__
        )
        message = f"agent run failed ({type(error).__name__})"
        return await asyncio.shield(_fail(pool, ticket_id, message))

    columns = outcome_columns(outcome, claimed.source, demo_mode=demo_mode)
    return await asyncio.shield(_save(pool, ticket_id, columns))


async def unprocessed_webhook_tickets(
    pool: AsyncConnectionPool,
    *,
    include_failed: bool = False,
    wait_seconds: float = POOL_TIMEOUT_SECONDS,
) -> list[UUID]:
    """Webhook tickets whose processing never started or was interrupted (and, with
    `include_failed`, those whose run failed), oldest first. Other sources never."""
    statuses = ["received", "failed"] if include_failed else ["received"]
    async with pool.connection(timeout=wait_seconds) as conn:
        return await repository.ticket_ids_to_process(conn, sorted(WEBHOOK_SOURCES), statuses)


async def decide_ticket(
    pool: AsyncConnectionPool,
    agent: TicketAgent,
    ticket_id: UUID,
    decision: HumanDecision,
    *,
    decided_by: str,
    demo_mode: bool,
) -> Ticket:
    """Apply a person's decision to a ticket that waits for approval. `decided_by` is
    who made it (the dashboard sends the signed-in operator's name). `demo_mode`
    (DEMO_MODE): an approved reply is recorded as not sent.

    The ticket row stays locked from the status check until the result is saved, so
    two decisions sent at the same time cannot both apply: the second one sees the new
    status and gets TicketNotAwaitingApproval.

    Resuming the graph commits its checkpoint before the row is saved. If saving the row
    failed after that, the row still says 'awaiting_approval' while the graph is done.
    The next decision repairs the row from the graph (the decision recorded there wins)
    and is refused, so a ticket can never stay stuck or be decided twice.
    """
    async with pool.connection(timeout=POOL_TIMEOUT_SECONDS) as conn, conn.transaction():
        locked = await repository.lock_status(conn, ticket_id)
        if locked is None:
            raise TicketNotFound(str(ticket_id))
        status, source = locked
        if status != "awaiting_approval":
            raise TicketNotAwaitingApproval(status)
        try:
            outcome = await agent.resume(str(ticket_id), decision, decided_by)
        except NotAwaitingApproval:
            outcome = await _finished_outcome(agent, ticket_id)
            await repository.update_ticket(
                conn, ticket_id, decision_columns(outcome, source, demo_mode=demo_mode)
            )
            logger.warning("Ticket %s: row repaired from its finished agent run", ticket_id)
        else:
            await repository.update_ticket(
                conn, ticket_id, decision_columns(outcome, source, demo_mode=demo_mode)
            )
            return await _require_ticket(conn, ticket_id)
    # Only reached after a repair, once the repaired row is committed.
    raise TicketNotAwaitingApproval(
        outcome.status, f"ticket was already decided ({outcome.status})"
    )


async def mark_for_reprocessing(
    pool: AsyncConnectionPool, ticket_id: UUID, *, requested_by: str, caps: FormSpendCaps
) -> Ticket:
    """Check that a ticket may be run again (failed, from the webhook) and record who
    asked. A test-form ticket's run counts against the test form's caps, like a new one
    (FormTurnedOff, FormSpendCapReached). The caller then schedules it, like startup
    recovery does; `process_ticket` claims it atomically, so asking twice never runs it
    twice."""
    async with pool.connection(timeout=POOL_TIMEOUT_SECONDS) as conn, conn.transaction():
        locked = await repository.lock_status(conn, ticket_id)
        if locked is None:
            raise TicketNotFound(str(ticket_id))
        status, source = locked
        if status != "failed":
            raise ReprocessNotAllowed(
                f"only a failed ticket can be reprocessed (ticket is {status})"
            )
        if source not in WEBHOOK_SOURCES:
            raise ReprocessNotAllowed(
                f"only tickets from the webhook can be reprocessed (source is {source})"
            )
        if source == "test_form":
            await start_capped_run(conn, ticket_id, caps)
        await repository.mark_for_reprocessing(conn, ticket_id, requested_by)
        return await _require_ticket(conn, ticket_id)


async def start_capped_run(conn: AsyncConnection, ticket_id: UUID, caps: FormSpendCaps) -> None:
    """Count one more test-form run, or refuse it. Inside the caller's transaction."""
    if caps.turned_off:
        raise FormTurnedOff
    await repository.lock_capped_intake(conn)
    check_spend_caps(await repository.form_usage(conn), caps)
    await repository.record_form_run(conn, ticket_id)


async def _finished_outcome(agent: TicketAgent, ticket_id: UUID) -> AgentOutcome:
    try:
        outcome = await agent.finish(str(ticket_id))
    except RuntimeError as error:
        raise TicketStateError(f"ticket {ticket_id} has no paused or finished run") from error
    if outcome.status == "awaiting_approval" or outcome.state.get("human_decision") is None:
        raise TicketStateError(f"ticket {ticket_id} has no recorded decision")
    return outcome


def decision_columns(
    outcome: AgentOutcome, source: TicketSource, *, demo_mode: bool
) -> dict[str, Any]:
    """The ticket columns for a run finished by a staff decision, read from the graph.

    An approved (or edited) reply is queued for sending in the same UPDATE.
    """
    decision = outcome.state.get("human_decision")
    if decision is None:
        raise TicketStateError("the finished run has no human decision")
    final_reply = outcome.state.get("final_reply")
    return {
        "status": outcome.status,
        "final_reply": final_reply,
        **delivery_columns(outcome.status, source, final_reply, demo_mode=demo_mode),
        "decision_action": decision["action"],
        "decided_by": decision["decided_by"],
        "decided_at": datetime.fromisoformat(decision["decided_at"]),
        "decision_note": decision["note"],
    }


async def get_ticket(pool: AsyncConnectionPool, ticket_id: UUID, embedding_model: str) -> Ticket:
    """One ticket with its LLM usage, each citation marked current or changed since drafting."""
    async with pool.connection(timeout=POOL_TIMEOUT_SECONDS) as conn:
        ticket = await _require_ticket(conn, ticket_id)
        usage = await repository.llm_usage(conn, ticket_id)
        ticket = ticket.model_copy(update={"llm_usage": usage})
        if not ticket.citations:
            return ticket
        current = await repository.current_chunk_hashes(
            conn, [citation.chunk_id for citation in ticket.citations], embedding_model
        )
    citations = [
        citation.model_copy(
            update={
                "is_current": current[citation.chunk_id] == citation.content_hash
                if citation.chunk_id in current
                else None
            }
        )
        for citation in ticket.citations
    ]
    return ticket.model_copy(update={"citations": citations})


async def ticket_counts(pool: AsyncConnectionPool, stuck_after_minutes: int) -> TicketCounts:
    """Tickets per status right now (every status listed, zeros included) and the replies
    that need a person: failed, or stuck in 'sending' for `stuck_after_minutes`."""
    async with pool.connection(timeout=POOL_TIMEOUT_SECONDS) as conn:
        rows = await repository.count_by_status(conn, stuck_after_minutes)
    by_status: dict[TicketStatus, int] = dict.fromkeys(get_args(TicketStatus), 0)
    for row in rows:
        by_status[row.status] = row.tickets
    return TicketCounts(
        total=sum(by_status.values()),
        by_status=by_status,
        replies_failed=sum(row.replies_failed for row in rows),
        replies_stuck=sum(row.replies_stuck for row in rows),
    )


async def list_tickets(
    pool: AsyncConnectionPool,
    filters: TicketFilters,
    limit: int,
    cursor: str | None,
    order: TicketOrder = "newest",
) -> TicketPage:
    """Raises InvalidCursor before touching the database if `cursor` is malformed or was
    made for the other sort order."""
    after = repository.decode_cursor(cursor, order) if cursor else None
    async with pool.connection(timeout=POOL_TIMEOUT_SECONDS) as conn:
        items, next_cursor = await repository.list_tickets(conn, filters, limit, after, order)
    return TicketPage(items=items, next_cursor=next_cursor)


# --- Helpers --------------------------------------------------------------------------


def ticket_input(ticket: Ticket) -> TicketInput:
    return TicketInput(
        ticket_id=str(ticket.id),
        customer_email=ticket.customer_email,
        customer_name=ticket.customer_name,
        subject=ticket.subject,
        body=ticket.body,
        received_at=ticket.received_at.isoformat(),
    )


def delivery_columns(
    status: str, source: TicketSource, final_reply: str | None, *, demo_mode: bool
) -> dict[str, Any]:
    """`reply_status` and `reply_error` for a finished run. 'pending' (queue the reply for
    sending) only for an approved reply to an email (n8n) ticket, and never in demo mode,
    where it is recorded as not sent with the reason. This is the one place that decides
    whether a reply will be emailed; the outbox refuses to hand out any in demo mode too."""
    approved = status in ("auto_approved", "approved") and bool(final_reply)
    if not approved or source not in SENDABLE_SOURCES:
        return {"reply_status": "none", "reply_error": None}
    if demo_mode:
        return {"reply_status": "none", "reply_error": DEMO_REPLY_NOT_SENT}
    return {"reply_status": "pending", "reply_error": None}


def outcome_columns(
    outcome: AgentOutcome, source: TicketSource, *, demo_mode: bool
) -> dict[str, Any]:
    """The ticket columns for a finished or paused agent run.

    An auto-approved reply is queued for sending in the same UPDATE.
    """
    state = outcome.state
    columns: dict[str, Any] = {
        "status": outcome.status,
        "category": state.get("category"),
        "confidence": state.get("confidence"),
        "intent": state.get("intent"),
        "order_number": state.get("order_number"),
        "order_snapshot": state.get("order"),
        "citations": state.get("citations", []),
        "tool_calls": state.get("tool_calls", []),
        "decision_summary": state.get("decision_summary"),
        "draft_reply": state.get("draft_reply"),
        "approval_required": state.get("approval_required"),
        "approval_reasons": state.get("approval_reasons", []),
        "final_reply": None,
        "reply_status": "none",
        "reply_error": None,
    }
    if outcome.status == "auto_approved":
        final_reply = state.get("final_reply")
        columns |= {
            "final_reply": final_reply,
            **delivery_columns(outcome.status, source, final_reply, demo_mode=demo_mode),
            "decision_action": "auto",
            "decided_by": AUTO_DECIDER,
            "decided_at": datetime.now(UTC),
        }
    return columns


async def _require_ticket(conn: AsyncConnection, ticket_id: UUID) -> Ticket:
    ticket = await repository.get_ticket(conn, ticket_id)
    if ticket is None:
        raise TicketNotFound(str(ticket_id))
    return ticket


async def _save(pool: AsyncConnectionPool, ticket_id: UUID, columns: dict[str, Any]) -> Ticket:
    async with pool.connection(timeout=POOL_TIMEOUT_SECONDS) as conn:
        await repository.update_ticket(conn, ticket_id, columns)
        return await _require_ticket(conn, ticket_id)


async def _release(pool: AsyncConnectionPool, ticket_id: UUID) -> None:
    try:
        async with pool.connection(timeout=POOL_TIMEOUT_SECONDS) as conn:
            await repository.release_claim(conn, ticket_id)
    except Exception as error:
        # The ticket stays 'processing'; the runbook explains how to recover it.
        logger.error("Could not release interrupted ticket %s: %s", ticket_id, type(error).__name__)


async def _fail(
    pool: AsyncConnectionPool,
    ticket_id: UUID,
    message: str,
    failure_reason: FailureReason | None = None,
) -> Ticket:
    async with pool.connection(timeout=POOL_TIMEOUT_SECONDS) as conn:
        await repository.mark_failed(conn, ticket_id, message, failure_reason)
        return await _require_ticket(conn, ticket_id)
