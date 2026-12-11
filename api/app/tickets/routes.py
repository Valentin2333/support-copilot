"""Ticket endpoints for the dashboard: list, detail and the approval decision.

There is deliberately no public endpoint that creates tickets: they arrive through the
signed webhook (milestone 6), or the demo seed command.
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
