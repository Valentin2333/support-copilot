"""Signed outbox endpoints for the sender (n8n): claim approved replies, report results.

Signed with OUTBOX_SECRET, which only n8n holds (the webhook secret does not open them).

n8n sends the email; the API decides what is sent and to whom. See the module docstring
of app/outbox/service.py for the at-most-once rule, and docs/runbooks/intake.md.
"""

import logging
from typing import Annotated, Any
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request, status
from psycopg_pool import AsyncConnectionPool, PoolTimeout

from app.config import Settings
from app.intake.signing import SIGNED_RESPONSES, signed_endpoint_docs, signed_json
from app.outbox import service
from app.outbox.models import ClaimRequest, OutboxReply, ReplyDelivery, ResultReport

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/outbox", tags=["outbox"])

_RESULT_ERRORS: dict[int | str, dict[str, Any]] = {
    status.HTTP_404_NOT_FOUND: {"description": "No ticket with this id"},
    status.HTTP_409_CONFLICT: {
        "description": "Not claimed under this claim_id, or another result was recorded"
    },
}


@router.post("/claim", responses=SIGNED_RESPONSES, openapi_extra=signed_endpoint_docs(ClaimRequest))
async def claim(
    request: Request, body: Annotated[ClaimRequest, Depends(signed_json(ClaimRequest, "outbox"))]
) -> list[OutboxReply]:
    """Claim up to `limit` approved replies to send. Repeating a claim_id returns the
    replies of that claim still waiting for a result, and claims nothing new. With
    DEMO_MODE on, always an empty list: the demo never emails anyone."""
    settings: Settings = request.app.state.settings
    try:
        return await service.claim_replies(
            _pool(request), body.claim_id, body.limit, demo_mode=settings.demo_mode
        )
    except (PoolTimeout, psycopg.Error) as error:
        raise _database_unavailable(error) from error


@router.post(
    "/{ticket_id}/result",
    responses=SIGNED_RESPONSES | _RESULT_ERRORS,
    openapi_extra=signed_endpoint_docs(ResultReport),
)
async def report_result(
    request: Request,
    ticket_id: UUID,
    body: Annotated[ResultReport, Depends(signed_json(ResultReport, "outbox"))],
) -> ReplyDelivery:
    """Record whether a claimed reply was sent. Repeating the same result is a no-op."""
    try:
        return await service.record_result(_pool(request), ticket_id, body)
    except service.ReplyNotFound as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="ticket not found") from error
    except service.ClaimMismatch as error:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(error)) from error
    except (PoolTimeout, psycopg.Error) as error:
        raise _database_unavailable(error) from error


def _pool(request: Request) -> AsyncConnectionPool:
    pool: AsyncConnectionPool = request.app.state.pool
    return pool


def _database_unavailable(error: Exception) -> HTTPException:
    logger.warning("Outbox request failed on the database: %s", type(error).__name__)
    return HTTPException(
        status.HTTP_503_SERVICE_UNAVAILABLE, detail="the outbox is unavailable: database error"
    )
