"""Outbox storage: the reply_* columns of `tickets`, in plain SQL.

Functions take a connection; the service decides what runs in one transaction.
"""

from typing import Any, LiteralString
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import dict_row

# Pending replies, oldest decision first. Rows another transaction holds are skipped,
# so two claims running at the same time never get the same reply.
CLAIM_SQL = """
WITH picked AS (
    SELECT id FROM tickets
    WHERE reply_status = 'pending'
    ORDER BY decided_at, id
    LIMIT %(limit)s
    FOR UPDATE SKIP LOCKED
),
claimed AS (
    UPDATE tickets
    SET reply_status = 'sending', reply_claim_id = %(claim_id)s, reply_claimed_at = now(),
        reply_error = NULL, updated_at = now()
    FROM picked
    WHERE tickets.id = picked.id
    RETURNING tickets.id, tickets.customer_email, tickets.subject, tickets.final_reply,
              tickets.message_id, tickets.decided_at
)
SELECT * FROM claimed ORDER BY decided_at, id
"""

STILL_SENDING_SQL = """
SELECT id, customer_email, subject, final_reply, message_id, decided_at
FROM tickets
WHERE reply_claim_id = %(claim_id)s AND reply_status = 'sending'
ORDER BY decided_at, id
"""

LOCK_DELIVERY_SQL = """
SELECT id, reply_status, reply_claim_id, reply_sent_at, reply_error
FROM tickets
WHERE id = %(id)s
FOR UPDATE
"""

RECORD_RESULT_SQL = """
UPDATE tickets
SET reply_status = CASE WHEN %(sent)s THEN 'sent' ELSE 'failed' END,
    reply_sent_at = CASE WHEN %(sent)s THEN now() END,
    reply_error = %(error)s,
    updated_at = now()
WHERE id = %(id)s AND reply_status = 'sending'
RETURNING id, reply_status, reply_claim_id, reply_sent_at, reply_error
"""

# A failed reply, or one stuck in 'sending' for at least `stuck_minutes`, back to pending.
# The old claim is dropped, so a late result from that claim gets a 409.
REQUEUE_SQL = """
UPDATE tickets
SET reply_status = 'pending', reply_claim_id = NULL, reply_claimed_at = NULL,
    reply_retried_by = %(retried_by)s, reply_retried_at = now(), updated_at = now()
WHERE id = %(id)s
  AND (reply_status = 'failed'
       OR (reply_status = 'sending'
           AND reply_claimed_at <= now() - make_interval(mins => %(stuck_minutes)s)))
RETURNING id
"""


async def lock_claim_id(conn: AsyncConnection, claim_id: UUID) -> None:
    """Serialise requests with the same claim_id until the transaction ends, so two
    copies of one claim sent at the same time cannot both claim replies."""
    await conn.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%(key)s, 0))",
        {"key": f"outbox-claim:{claim_id}"},
    )


async def claim_id_used(conn: AsyncConnection, claim_id: UUID) -> bool:
    cursor = await conn.execute(
        "SELECT EXISTS (SELECT 1 FROM tickets WHERE reply_claim_id = %(claim_id)s)",
        {"claim_id": claim_id},
    )
    row = await cursor.fetchone()
    return bool(row and row[0])


async def replies_still_sending(conn: AsyncConnection, claim_id: UUID) -> list[dict[str, Any]]:
    """The replies of an earlier claim that have no result yet."""
    return await _all(conn, STILL_SENDING_SQL, {"claim_id": claim_id})


async def claim_pending(conn: AsyncConnection, claim_id: UUID, limit: int) -> list[dict[str, Any]]:
    """Move up to `limit` pending replies to 'sending' under `claim_id`."""
    return await _all(conn, CLAIM_SQL, {"claim_id": claim_id, "limit": limit})


async def lock_delivery(conn: AsyncConnection, ticket_id: UUID) -> dict[str, Any] | None:
    """The reply's delivery columns, with the row locked until the transaction ends."""
    rows = await _all(conn, LOCK_DELIVERY_SQL, {"id": ticket_id})
    return rows[0] if rows else None


async def record_result(
    conn: AsyncConnection, ticket_id: UUID, sent: bool, error: str | None
) -> dict[str, Any]:
    """'sent' (with the time) or 'failed' (with the error) for a reply being sent.
    The caller has checked, under the row lock, that the reply is 'sending'."""
    params = {"id": ticket_id, "sent": sent, "error": None if sent else error}
    rows = await _all(conn, RECORD_RESULT_SQL, params)
    return rows[0]


async def requeue(
    conn: AsyncConnection, ticket_id: UUID, stuck_minutes: int, retried_by: str
) -> bool:
    """Back to 'pending' if the reply failed or is stuck. False if neither applies."""
    params = {"id": ticket_id, "stuck_minutes": stuck_minutes, "retried_by": retried_by}
    rows = await _all(conn, REQUEUE_SQL, params)
    return bool(rows)


async def reply_status(conn: AsyncConnection, ticket_id: UUID) -> str | None:
    cursor = await conn.execute(
        "SELECT reply_status FROM tickets WHERE id = %(id)s", {"id": ticket_id}
    )
    row = await cursor.fetchone()
    return str(row[0]) if row else None


async def _all(
    conn: AsyncConnection, query: LiteralString, params: dict[str, Any]
) -> list[dict[str, Any]]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(query, params)
        return await cur.fetchall()
