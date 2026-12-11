"""`POST /webhooks/email`: the signed intake endpoint for customer emails.

n8n (and, from milestone 8, the dashboard's test form, signing server-side) posts each
email here, signed with WEBHOOK_SECRET. The ticket is stored and the response sent at
once; the agent runs in the background (app/intake/runner.py). `message_id` makes the
call idempotent: a repeat returns the existing ticket and starts no second run, unless
the first run was lost (the ticket is still 'received').
"""

import logging
from typing import Annotated, Any

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from psycopg_pool import AsyncConnectionPool, PoolTimeout

from app.intake.models import EmailWebhook, IntakeResult
from app.intake.runner import IntakeRunner
from app.intake.signing import SIGNED_RESPONSES, signed_endpoint_docs, signed_json
from app.tickets import service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks", tags=["intake"])

_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_200_OK: {"description": "Duplicate message_id", "model": IntakeResult},
    **SIGNED_RESPONSES,
}


@router.post(
    "/email",
    status_code=status.HTTP_202_ACCEPTED,
    responses=_RESPONSES,
    openapi_extra=signed_endpoint_docs(EmailWebhook),
)
async def receive_email(
    request: Request,
    response: Response,
    email: Annotated[EmailWebhook, Depends(signed_json(EmailWebhook, "webhook"))],
) -> IntakeResult:
    """Store a customer email as a ticket (202) and process it in the background.
    A duplicate message_id returns the existing ticket (200, created=false)."""
    pool: AsyncConnectionPool = request.app.state.pool
    try:
        result = await service.create_ticket(pool, email.to_new_ticket())
    except psycopg.DataError as error:
        # Data the database cannot store, but that slipped past the payload checks. A 422,
        # not a 503: retrying the same email would fail the same way forever.
        logger.warning("Email intake refused by the database: %s", type(error).__name__)
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail="the email cannot be stored"
        ) from error
    except (PoolTimeout, psycopg.Error) as error:
        logger.warning("Email intake failed on the database: %s", type(error).__name__)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="intake is unavailable: database error"
        ) from error

    ticket = result.ticket
    # A duplicate of a ticket still 'received' means its run was lost: schedule it again.
    # process_ticket claims the ticket atomically, so a second run can never happen.
    if result.created or ticket.status == "received":
        runner: IntakeRunner = request.app.state.intake
        runner.schedule(ticket.id)
    if not result.created:
        response.status_code = status.HTTP_200_OK
    return IntakeResult(ticket_id=ticket.id, created=result.created, status=ticket.status)
