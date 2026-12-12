"""The signed intake endpoints for customer emails, one per caller:

- `POST /webhooks/email`: n8n, signed with WEBHOOK_SECRET. Real customers; never capped.
- `POST /webhooks/test-form`: the dashboard's test form, signed server-side with
  TEST_FORM_SECRET. The ticket's source is always 'test_form', and the test form's spend
  caps apply (TEST_FORM_MAX_PER_HOUR, TEST_FORM_MAX_PER_DAY): at a cap the answer is 429
  with Retry-After and nothing is created; with a cap of 0 it is 503 (turned off).

The ticket is stored and the response sent at once; the agent runs in the background
(app/intake/runner.py). `message_id` makes both calls idempotent: a repeat returns the
existing ticket and starts no second run, unless the first run was lost (the ticket is
still 'received').
"""

import logging
from collections.abc import Awaitable
from typing import Annotated, Any

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from psycopg_pool import AsyncConnectionPool, PoolTimeout

from app.intake.models import EmailWebhook, FormEmail, IntakeResult
from app.intake.runner import IntakeRunner
from app.intake.signing import SIGNED_RESPONSES, signed_endpoint_docs, signed_json
from app.tickets import service
from app.tickets.models import CreateTicketResult

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks", tags=["intake"])

FORM_TURNED_OFF = "the test form is turned off"
FORM_LIMIT_REACHED = "the test form's limit is reached; try again later"

_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_200_OK: {"description": "Duplicate message_id", "model": IntakeResult},
    **SIGNED_RESPONSES,
}
_FORM_RESPONSES: dict[int | str, dict[str, Any]] = {
    **_RESPONSES,
    status.HTTP_429_TOO_MANY_REQUESTS: {
        "description": "The hourly or daily cap is reached (see Retry-After)"
    },
    status.HTTP_503_SERVICE_UNAVAILABLE: {
        "description": "Signing not configured, the test form is turned off (a cap of 0), "
        "or the database is unavailable"
    },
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
    """Store a customer email from n8n as a ticket (202) and process it in the background.
    A duplicate message_id returns the existing ticket (200, created=false)."""
    pool: AsyncConnectionPool = request.app.state.pool
    result = await store(service.create_ticket(pool, email.to_new_ticket("n8n")))
    return accept(request, response, result)


@router.post(
    "/test-form",
    status_code=status.HTTP_202_ACCEPTED,
    responses=_FORM_RESPONSES,
    openapi_extra=signed_endpoint_docs(FormEmail),
)
async def receive_test_form(
    request: Request,
    response: Response,
    email: Annotated[FormEmail, Depends(signed_json(FormEmail, "test_form"))],
) -> IntakeResult:
    """Store an email from the dashboard's test form, within its spend caps. Its reply
    is shown in the dashboard only, never emailed."""
    pool: AsyncConnectionPool = request.app.state.pool
    caps = service.FormSpendCaps.from_settings(request.app.state.settings)
    try:
        created = service.create_capped_ticket(pool, email.to_new_ticket("test_form"), caps)
        result = await store(created)
    except (service.FormTurnedOff, service.FormSpendCapReached) as error:
        raise spend_cap_refusal(error) from error
    return accept(request, response, result)


async def store(creating: Awaitable[CreateTicketResult]) -> CreateTicketResult:
    """Await the insert, turning database errors into the right HTTP answer."""
    try:
        return await creating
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


def accept(request: Request, response: Response, result: CreateTicketResult) -> IntakeResult:
    ticket = result.ticket
    # A duplicate of a ticket still 'received' means its run was lost: schedule it again.
    # process_ticket claims the ticket atomically, so a second run can never happen.
    if result.created or ticket.status == "received":
        runner: IntakeRunner = request.app.state.intake
        runner.schedule(ticket.id)
    if not result.created:
        response.status_code = status.HTTP_200_OK
    return IntakeResult(ticket_id=ticket.id, created=result.created, status=ticket.status)


def spend_cap_refusal(error: service.FormTurnedOff | service.FormSpendCapReached) -> HTTPException:
    """503 when the test form is turned off; 429 with Retry-After at a cap. Also used when
    reprocessing a test-form ticket (app/tickets/routes.py)."""
    if isinstance(error, service.FormTurnedOff):
        return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=FORM_TURNED_OFF)
    logger.warning("Test form refused: its spend cap is reached")
    return HTTPException(
        status.HTTP_429_TOO_MANY_REQUESTS,
        detail=FORM_LIMIT_REACHED,
        headers={"Retry-After": str(error.retry_after_s)},
    )
