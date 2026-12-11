"""Ticket endpoints for the dashboard: list, detail, the approval decision and retrying
a reply that could not be sent.

There is deliberately no unsigned endpoint that creates tickets: they arrive through the
signed webhook `POST /webhooks/email` (app/intake/routes.py), or the demo seed command.
Approved replies leave through the signed outbox (app/outbox/routes.py).

These endpoints are unauthenticated for now; dashboard auth arrives in milestone 8.
"""

import logging
from typing import Annotated, Any
from uuid import UUID

import psycopg
from fastapi import APIRouter, HTTPException, Query, Request, status
from psycopg_pool import AsyncConnectionPool, PoolTimeout

from app.agent.graph import AgentNodeError, TicketAgent
from app.agent.schemas import Category, HumanDecision
from app.config import Settings
from app.llm.embeddings import active_embedding_model
from app.outbox import service as outbox
from app.tickets import service
from app.tickets.models import Ticket, TicketFilters, TicketPage, TicketStatus
from app.tickets.repository import InvalidCursor

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/tickets", tags=["tickets"])

DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 100

Responses = dict[int | str, dict[str, Any]]
_UNAVAILABLE: Responses = {
    status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "Database unavailable"}
}
_NOT_FOUND: Responses = {status.HTTP_404_NOT_FOUND: {"description": "No ticket with this id"}}
_CONFLICT: Responses = {status.HTTP_409_CONFLICT: {"description": "Not awaiting approval"}}
_RETRY_CONFLICT: Responses = {
    status.HTTP_409_CONFLICT: {"description": "The reply is not failed or stuck"}
}


@router.get("", responses=_UNAVAILABLE)
async def list_tickets(
    request: Request,
    status_filter: Annotated[TicketStatus | None, Query(alias="status")] = None,
    category: Category | None = None,
    approval_required: bool | None = None,
    q: Annotated[
        str | None, Query(max_length=200, description="Text in the subject or customer email")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = DEFAULT_PAGE_SIZE,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> TicketPage:
    """Tickets, newest first. Follow `next_cursor` for the next page."""
    filters = TicketFilters(
        status=status_filter,
        category=category,
        approval_required=approval_required,
        text=q.strip() if q and q.strip() else None,
    )
    try:
        return await service.list_tickets(pool_of(request), filters, limit, cursor)
    except InvalidCursor as error:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail="invalid cursor"
        ) from error
    except (PoolTimeout, psycopg.Error) as error:
        raise database_unavailable(error) from error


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
async def decide(request: Request, ticket_id: UUID, decision: HumanDecision) -> Ticket:
    """Approve, edit or reject the draft of a ticket that waits for approval."""
    agent: TicketAgent = request.app.state.agent
    try:
        return await service.decide_ticket(pool_of(request), agent, ticket_id, decision)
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
async def retry_reply(request: Request, ticket_id: UUID) -> Ticket:
    """Queue a failed reply, or one stuck in 'sending' for 15 minutes, for sending again.

    A reply stuck in 'sending' may already have reached the customer (the sender can
    crash after sending and before reporting), so a retry can deliver it twice.
    """
    settings: Settings = request.app.state.settings
    pool = pool_of(request)
    try:
        await outbox.retry_reply(pool, ticket_id)
        return await service.get_ticket(pool, ticket_id, active_embedding_model(settings))
    except (outbox.ReplyNotFound, service.TicketNotFound) as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="ticket not found") from error
    except outbox.RetryNotAllowed as error:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(error)) from error
    except (PoolTimeout, psycopg.Error) as error:
        raise database_unavailable(error) from error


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
