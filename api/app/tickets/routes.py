"""Ticket endpoints for the dashboard: list, counts, detail, the approval decision,
running a failed ticket again and retrying a reply that could not be sent.

Only the dashboard's server calls them, with its service token (app/auth/dashboard.py).
The three that change a ticket also need X-Copilot-Actor, the operator's name, which is
stored with the change (`decided_by`, `reprocessed_by`, `reply_retried_by`).

There is deliberately no endpoint here that creates tickets: they arrive through the
signed webhook `POST /webhooks/email` (app/intake/routes.py), or the demo seed command.
Approved replies leave through the signed outbox (app/outbox/routes.py).
"""

import logging
from typing import Annotated, Any
from uuid import UUID

import psycopg
from fastapi import APIRouter, HTTPException, Query, Request, status
from psycopg_pool import AsyncConnectionPool, PoolTimeout

from app.agent.graph import AgentNodeError, TicketAgent
from app.agent.schemas import Category, HumanDecision
from app.auth.dashboard import DASHBOARD_ACCESS, DASHBOARD_RESPONSES, Actor
from app.config import Settings
from app.intake.routes import spend_cap_refusal
from app.intake.runner import IntakeRunner
from app.llm.embeddings import active_embedding_model
from app.outbox import service as outbox
from app.tickets import service
from app.tickets.models import (
    Ticket,
    TicketCounts,
    TicketFilters,
    TicketOrder,
    TicketPage,
    TicketStatus,
)
from app.tickets.repository import InvalidCursor

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/tickets",
    tags=["tickets"],
    dependencies=[DASHBOARD_ACCESS],
    responses=DASHBOARD_RESPONSES,
)

DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 100

Responses = dict[int | str, dict[str, Any]]
_UNAVAILABLE: Responses = {
    status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "Database unavailable"}
}
_NOT_FOUND: Responses = {status.HTTP_404_NOT_FOUND: {"description": "No ticket with this id"}}
_CONFLICT: Responses = {status.HTTP_409_CONFLICT: {"description": "Not awaiting approval"}}
_REPROCESS_ERRORS: Responses = {
    status.HTTP_409_CONFLICT: {"description": "Not failed, or not from the webhook"},
    status.HTTP_429_TOO_MANY_REQUESTS: {"description": "Test form: a spend cap is reached"},
    status.HTTP_503_SERVICE_UNAVAILABLE: {
        "description": "Database unavailable, the API is shutting down, or the test form is "
        "turned off"
    },
}
_RETRY_CONFLICT: Responses = {
    status.HTTP_409_CONFLICT: {"description": "The reply is not failed or stuck, or demo mode"}
}


@router.get("", responses=_UNAVAILABLE)
async def list_tickets(
    request: Request,
    statuses: Annotated[
        list[TicketStatus] | None,
        Query(alias="status", description="Repeat for several: status=received&status=failed"),
    ] = None,
    category: Category | None = None,
    approval_required: bool | None = None,
    q: Annotated[
        str | None, Query(max_length=200, description="Text in the subject or customer email")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    order: Annotated[TicketOrder, Query(description="By received_at")] = "newest",
) -> TicketPage:
    """Tickets, newest (or oldest) first. Follow `next_cursor` for the next page, with
    the same filters and order."""
    filters = TicketFilters(
        statuses=tuple(dict.fromkeys(statuses or [])),
        category=category,
        approval_required=approval_required,
        text=q.strip() if q and q.strip() else None,
    )
    try:
        return await service.list_tickets(pool_of(request), filters, limit, cursor, order)
    except InvalidCursor as error:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail="invalid cursor"
        ) from error
    except (PoolTimeout, psycopg.Error) as error:
        raise database_unavailable(error) from error


@router.get("/summary", responses=_UNAVAILABLE)
async def ticket_counts(request: Request) -> TicketCounts:
    """Tickets per status and replies that need a person, for the navigation badges."""
    try:
        return await service.ticket_counts(pool_of(request), outbox.STUCK_AFTER_MINUTES)
    except (PoolTimeout, psycopg.Error) as error:
        raise database_unavailable(error) from error


# Declared after /summary: "/{ticket_id}" would otherwise match "/summary" first.
@router.get("/{ticket_id}", responses=_NOT_FOUND | _UNAVAILABLE)
async def get_ticket(request: Request, ticket_id: UUID) -> Ticket:
    """One ticket with its order snapshot, cited policy text, tool calls and decision."""
    settings: Settings = request.app.state.settings
    try:
        return await service.get_ticket(
            pool_of(request), ticket_id, active_embedding_model(settings)
        )
    except service.TicketNotFound as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="ticket not found") from error
    except (PoolTimeout, psycopg.Error) as error:
        raise database_unavailable(error) from error


@router.post(
    "/{ticket_id}/decision",
    responses=_NOT_FOUND | _CONFLICT | _UNAVAILABLE,
)
async def decide(
    request: Request, ticket_id: UUID, decision: HumanDecision, actor: Actor
) -> Ticket:
    """Approve, edit or reject the draft of a ticket that waits for approval. The
    operator in X-Copilot-Actor is stored as `decided_by`."""
    agent: TicketAgent = request.app.state.agent
    settings: Settings = request.app.state.settings
    try:
        return await service.decide_ticket(
            pool_of(request),
            agent,
            ticket_id,
            decision,
            decided_by=actor,
            demo_mode=settings.demo_mode,
        )
    except service.TicketNotFound as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="ticket not found") from error
    except service.TicketNotAwaitingApproval as error:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(error)) from error
    except (AgentNodeError, service.TicketStateError) as error:
        logger.warning("Decision on ticket %s failed: %s", ticket_id, type(error).__name__)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="the decision could not be applied"
        ) from error
    except (PoolTimeout, psycopg.Error) as error:
        raise database_unavailable(error) from error


@router.post("/{ticket_id}/reply/retry", responses=_NOT_FOUND | _RETRY_CONFLICT | _UNAVAILABLE)
async def retry_reply(request: Request, ticket_id: UUID, actor: Actor) -> Ticket:
    """Queue a failed reply, or one stuck in 'sending' for 15 minutes, for sending again.
    The operator in X-Copilot-Actor is stored as `reply_retried_by`.

    A reply stuck in 'sending' may already have reached the customer (the sender can
    crash after sending and before reporting), so a retry can deliver it twice.
    With DEMO_MODE on, always 409: the demo never emails anyone.
    """
    settings: Settings = request.app.state.settings
    pool = pool_of(request)
    try:
        await outbox.retry_reply(pool, ticket_id, retried_by=actor, demo_mode=settings.demo_mode)
        return await service.get_ticket(pool, ticket_id, active_embedding_model(settings))
    except (outbox.ReplyNotFound, service.TicketNotFound) as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="ticket not found") from error
    except outbox.RetryNotAllowed as error:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(error)) from error
    except (PoolTimeout, psycopg.Error) as error:
        raise database_unavailable(error) from error


@router.post(
    "/{ticket_id}/reprocess",
    status_code=status.HTTP_202_ACCEPTED,
    responses=_NOT_FOUND | _REPROCESS_ERRORS,
)
async def reprocess(request: Request, ticket_id: UUID, actor: Actor) -> Ticket:
    """Run the agent again on a failed ticket that came in through the webhook (n8n or
    the test form), for example after a model provider outage. It runs in the background,
    like a new email, with the API's model (a real one costs money); the ticket returned
    is still 'failed'. The operator in X-Copilot-Actor is stored as `reprocessed_by`.

    A test-form ticket's run counts against the test form's caps (429 or 503 like the
    test form). While the API shuts down, the answer is 503 and nothing is recorded."""
    runner: IntakeRunner = request.app.state.intake
    if runner.is_closing:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="the API is shutting down; try again"
        )
    caps = service.FormSpendCaps.from_settings(request.app.state.settings)
    try:
        ticket = await service.mark_for_reprocessing(
            pool_of(request), ticket_id, requested_by=actor, caps=caps
        )
    except service.TicketNotFound as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="ticket not found") from error
    except service.ReprocessNotAllowed as error:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(error)) from error
    except (service.FormTurnedOff, service.FormSpendCapReached) as error:
        raise spend_cap_refusal(error) from error
    except (PoolTimeout, psycopg.Error) as error:
        raise database_unavailable(error) from error
    # False when already scheduled: that run picks the ticket up, which is fine.
    runner.schedule(ticket.id)
    return ticket


def pool_of(request: Request) -> AsyncConnectionPool:
    pool: AsyncConnectionPool = request.app.state.pool
    return pool


def database_unavailable(error: Exception) -> HTTPException:
    # The error class only: psycopg messages can include query parameters (ticket data).
    logger.warning("Ticket request failed on the database: %s", type(error).__name__)
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="tickets are unavailable: database error",
    )
