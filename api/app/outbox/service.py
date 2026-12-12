"""Outbox use cases: hand approved replies to the sender, record results, retry.

Delivery is at most once. A claimed reply ('sending') is never handed out again by
itself: if the sender crashed after sending but before reporting, a second claim would
email the customer twice. A person can put a failed reply, or one stuck in 'sending'
for 15 minutes, back in the queue (`retry_reply`), knowing it may then arrive twice.

Demo mode (DEMO_MODE): nothing is ever handed to the sender. A claim returns no replies
(a repeated claim_id too, so replies claimed before demo mode was turned on are not handed
out again), and a retry is refused. This is the outbox's own check, independent of
`delivery_columns` in app/tickets/service.py, which queues nothing in demo mode either.
"""

import re
from typing import Any
from uuid import UUID

from psycopg_pool import AsyncConnectionPool

from app.outbox import repository
from app.outbox.models import OutboxReply, ReplyDelivery, ResultReport

POOL_TIMEOUT_SECONDS = 5.0
STUCK_AFTER_MINUTES = 15
MAX_ERROR_CHARS = 300
DEFAULT_SEND_ERROR = "send failed (no reason given)"

_ALREADY_A_REPLY = re.compile(r"re\s*:", re.IGNORECASE)
# C0 and C1 controls and DEL (ESC, BEL, NUL, ...): never part of a subject line.
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f-\x9f]")


class ReplyNotFound(LookupError):
    pass


class ClaimMismatch(RuntimeError):
    """The result does not belong to the reply's current claim (or contradicts it)."""


class RetryNotAllowed(RuntimeError):
    """The reply is not failed or stuck (or the API runs in demo mode), so putting it back
    in the queue is refused."""


DEMO_MODE_RETRY = "the API runs in demo mode (DEMO_MODE): replies are never emailed"


async def claim_replies(
    pool: AsyncConnectionPool, claim_id: UUID, limit: int, *, demo_mode: bool
) -> list[OutboxReply]:
    """Claim up to `limit` pending replies. A claim_id that was used before returns that
    claim's replies still waiting for a result, and never claims more. In demo mode,
    always nothing, without touching the database."""
    if demo_mode:
        return []
    async with pool.connection(timeout=POOL_TIMEOUT_SECONDS) as conn, conn.transaction():
        await repository.lock_claim_id(conn, claim_id)
        if await repository.claim_id_used(conn, claim_id):
            rows = await repository.replies_still_sending(conn, claim_id)
        else:
            rows = await repository.claim_pending(conn, claim_id, limit)
    return [outbox_reply(row) for row in rows]


async def record_result(
    pool: AsyncConnectionPool, ticket_id: UUID, report: ResultReport
) -> ReplyDelivery:
    """Mark a claimed reply 'sent' or 'failed'. Repeating the same result changes nothing;
    a result for another claim, or contradicting the recorded one, is a ClaimMismatch."""
    wanted = "sent" if report.sent else "failed"
    async with pool.connection(timeout=POOL_TIMEOUT_SECONDS) as conn, conn.transaction():
        row = await repository.lock_delivery(conn, ticket_id)
        if row is None:
            raise ReplyNotFound(str(ticket_id))
        if row["reply_claim_id"] != report.claim_id:
            raise ClaimMismatch("this reply is not claimed under that claim_id")
        if row["reply_status"] == wanted:
            return delivery(row)  # a repeated report
        if row["reply_status"] != "sending":
            raise ClaimMismatch(f"the reply is already {row['reply_status']}")
        error = None if report.sent else short_error(report.error)
        updated = await repository.record_result(conn, ticket_id, report.sent, error)
    return delivery(updated)


async def retry_reply(
    pool: AsyncConnectionPool, ticket_id: UUID, *, retried_by: str, demo_mode: bool
) -> None:
    """Put a failed reply, or one stuck in 'sending', back in the queue, recording who did.
    Always refused in demo mode."""
    if demo_mode:
        raise RetryNotAllowed(DEMO_MODE_RETRY)
    async with pool.connection(timeout=POOL_TIMEOUT_SECONDS) as conn, conn.transaction():
        if await repository.requeue(conn, ticket_id, STUCK_AFTER_MINUTES, retried_by):
            return
        status = await repository.reply_status(conn, ticket_id)
    if status is None:
        raise ReplyNotFound(str(ticket_id))
    if status == "sending":
        raise RetryNotAllowed(
            f"the reply is being sent; retry is allowed {STUCK_AFTER_MINUTES} minutes "
            "after it was claimed"
        )
    raise RetryNotAllowed(f"only a failed or stuck reply can be retried (reply is {status})")


# --- Helpers --------------------------------------------------------------------------


def outbox_reply(row: dict[str, Any]) -> OutboxReply:
    return OutboxReply(
        ticket_id=row["id"],
        to=row["customer_email"],
        subject=reply_subject(row["subject"]),
        text=row["final_reply"],
        in_reply_to=row["message_id"],
    )


def reply_subject(subject: str) -> str:
    """'Re: ' + the subject, on one line (no CR/LF or other control character can reach a
    mail header), without doubling an existing 'Re:'."""
    one_line = " ".join(_CONTROL_CHARACTERS.sub(" ", subject).split())
    if _ALREADY_A_REPLY.match(one_line):
        return one_line
    return f"Re: {one_line}".rstrip()


def short_error(error: str | None) -> str:
    """One line without control characters (a NUL could not even be stored), at most
    MAX_ERROR_CHARS characters."""
    one_line = " ".join(_CONTROL_CHARACTERS.sub(" ", error or "").split())
    return one_line[:MAX_ERROR_CHARS] or DEFAULT_SEND_ERROR


def delivery(row: dict[str, Any]) -> ReplyDelivery:
    return ReplyDelivery(
        ticket_id=row["id"],
        reply_status=row["reply_status"],
        reply_sent_at=row["reply_sent_at"],
        reply_error=row["reply_error"],
    )
