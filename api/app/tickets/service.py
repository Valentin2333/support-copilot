"""Ticket use cases: create, process with the agent, decide, read.

These are the functions other parts of the system call: the signed webhook
(app/intake) calls `create_ticket`, then `process_ticket` in the background; the
dashboard reads tickets and posts decisions through `decide_ticket`.

Approving a reply (automatically or by a person) also queues it for sending: the same
UPDATE sets `reply_status = 'pending'` (see `reply_status_for`), and the outbox
(app/outbox) hands it to n8n from there.
"""

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from app.agent.graph import AgentNodeError, AgentOutcome, NotAwaitingApproval, TicketAgent
from app.agent.schemas import HumanDecision, TicketInput
from app.llm.call_log import ticket_scope
from app.tickets import repository
from app.tickets.models import (
    CreateTicketResult,
    NewTicket,
    ReplyStatus,
    Ticket,
    TicketFilters,
    TicketPage,
    TicketSource,
)

logger = logging.getLogger(__name__)

POOL_TIMEOUT_SECONDS = 5.0
# Who decided when no person was involved. Real staff identities arrive with auth.
AUTO_DECIDER = "policy_gate"
DEFAULT_STAFF_DECIDER = "staff"
# Tickets that arrive through the signed webhook. Only these are processed in the
# background, recovered on startup and handled by `process_pending`; demo and eval
# tickets are processed by whoever created them.
WEBHOOK_SOURCES: frozenset[TicketSource] = frozenset({"n8n", "test_form"})
# Replies are emailed only to customers who wrote in by email (n8n). Test-form replies are
# shown in the dashboard only; demo and eval tickets have made-up addresses. A database
# constraint agrees (migration 0005).
SENDABLE_SOURCES: frozenset[TicketSource] = frozenset({"n8n"})


class TicketNotFound(LookupError):
    pass


class TicketNotAwaitingApproval(RuntimeError):
    """The ticket cannot take a decision: it is in another status, or was decided already."""

    def __init__(self, status: str, message: str | None = None) -> None:
        super().__init__(message or f"ticket is {status}, not awaiting approval")
        self.status = status


class TicketStateError(RuntimeError):
    """The ticket row and its agent run disagree in a way that cannot be repaired here."""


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


async def process_ticket(pool: AsyncConnectionPool, agent: TicketAgent, ticket_id: UUID) -> Ticket:
    """Run the agent on a new (or previously failed) ticket and store the result.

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
        return await _run_agent(pool, agent, claimed)
    except asyncio.CancelledError:
        if claimed is not None:
            # Shielded: the release must finish even though this task is being cancelled.
            # If the claim itself was rolled back, the release finds nothing to do.
            await asyncio.shield(_release(pool, ticket_id))
        raise


async def _run_agent(pool: AsyncConnectionPool, agent: TicketAgent, claimed: Ticket) -> Ticket:
    ticket_id = claimed.id
    try:
        # Every LLM call of this run is logged against the ticket.
        with ticket_scope(str(ticket_id)):
            outcome = await agent.start(ticket_input(claimed))
    except AgentNodeError as error:
        return await asyncio.shield(_fail(pool, ticket_id, error.safe_message))
    except Exception as error:
        logger.error(
            "Agent run for ticket %s failed outside a node: %s", ticket_id, type(error).__name__
        )
        message = f"agent run failed ({type(error).__name__})"
        return await asyncio.shield(_fail(pool, ticket_id, message))

    columns = outcome_columns(outcome, claimed.source)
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
    decided_by: str = DEFAULT_STAFF_DECIDER,
) -> Ticket:
    """Apply a staff decision to a ticket that waits for approval.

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
            await repository.update_ticket(conn, ticket_id, decision_columns(outcome, source))
            logger.warning("Ticket %s: row repaired from its finished agent run", ticket_id)
        else:
            await repository.update_ticket(conn, ticket_id, decision_columns(outcome, source))
            return await _require_ticket(conn, ticket_id)
    # Only reached after a repair, once the repaired row is committed.
    raise TicketNotAwaitingApproval(
        outcome.status, f"ticket was already decided ({outcome.status})"
    )


async def _finished_outcome(agent: TicketAgent, ticket_id: UUID) -> AgentOutcome:
    try:
        outcome = await agent.finish(str(ticket_id))
    except RuntimeError as error:
        raise TicketStateError(f"ticket {ticket_id} has no paused or finished run") from error
    if outcome.status == "awaiting_approval" or outcome.state.get("human_decision") is None:
        raise TicketStateError(f"ticket {ticket_id} has no recorded decision")
    return outcome


def decision_columns(outcome: AgentOutcome, source: TicketSource) -> dict[str, Any]:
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
        "reply_status": reply_status_for(outcome.status, source, final_reply),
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


async def list_tickets(
    pool: AsyncConnectionPool, filters: TicketFilters, limit: int, cursor: str | None
) -> TicketPage:
    """Raises InvalidCursor before touching the database if `cursor` is malformed."""
    after = repository.decode_cursor(cursor) if cursor else None
    async with pool.connection(timeout=POOL_TIMEOUT_SECONDS) as conn:
        items, next_cursor = await repository.list_tickets(conn, filters, limit, after)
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


def reply_status_for(status: str, source: TicketSource, final_reply: str | None) -> ReplyStatus:
    """'pending' (queue the reply for sending) only for an approved reply to a webhook
    ticket. This is the one place that decides whether a reply will be emailed."""
    approved = status in ("auto_approved", "approved") and bool(final_reply)
    return "pending" if approved and source in SENDABLE_SOURCES else "none"


def outcome_columns(outcome: AgentOutcome, source: TicketSource) -> dict[str, Any]:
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
    }
    if outcome.status == "auto_approved":
        final_reply = state.get("final_reply")
        columns |= {
            "final_reply": final_reply,
            "reply_status": reply_status_for(outcome.status, source, final_reply),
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


async def _fail(pool: AsyncConnectionPool, ticket_id: UUID, message: str) -> Ticket:
    async with pool.connection(timeout=POOL_TIMEOUT_SECONDS) as conn:
        await repository.mark_failed(conn, ticket_id, message)
        return await _require_ticket(conn, ticket_id)
