"""Ticket storage: plain SQL over one psycopg connection per call.

Functions take a connection, not the pool, so the service decides what runs in one
transaction (see `decide_ticket`, which holds a row lock while it resumes the agent).
"""

import base64
import binascii
import json
from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection, sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.agent.schemas import FailureReason
from app.tickets.models import (
    FormUsage,
    LLMUsage,
    NewTicket,
    StatusCount,
    Ticket,
    TicketFilters,
    TicketOrder,
    TicketSource,
    TicketStatus,
    TicketSummary,
)

SUMMARY_COLUMNS = (
    "id",
    "message_id",
    "customer_email",
    "customer_name",
    "subject",
    "source",
    "received_at",
    "status",
    "category",
    "confidence",
    "order_number",
    "approval_required",
    "approval_reasons",
    "decision_action",
    "reply_status",
    "failure_reason",
    "created_at",
    "updated_at",
)
DETAIL_COLUMNS = (
    *SUMMARY_COLUMNS,
    "body",
    "intent",
    "order_snapshot",
    "citations",
    "tool_calls",
    "decision_summary",
    "draft_reply",
    "final_reply",
    "decided_by",
    "decided_at",
    "decision_note",
    "error",
    "reprocessed_by",
    "reprocessed_at",
    "reply_claimed_at",
    "reply_sent_at",
    "reply_error",
    "reply_retried_by",
    "reply_retried_at",
)
# The ticket's known LLM cost so far (null without priced calls), from the call log.
_LLM_COST_SQL = sql.SQL(
    "(SELECT sum(c.cost_usd) FROM llm_calls AS c WHERE c.ticket_id = tickets.id) AS llm_cost_usd"
)
_SUMMARY_SQL = sql.SQL(", ").join([*map(sql.Identifier, SUMMARY_COLUMNS), _LLM_COST_SQL])
_DETAIL_SQL = sql.SQL(", ").join([*map(sql.Identifier, DETAIL_COLUMNS), _LLM_COST_SQL])

LLM_USAGE_SQL = """
SELECT count(*)                                          AS calls,
       coalesce(sum(prompt_tokens), 0)                   AS prompt_tokens,
       coalesce(sum(completion_tokens), 0)               AS completion_tokens,
       coalesce(sum(total_tokens), 0)                    AS total_tokens,
       coalesce(bool_or(tokens_estimated), false)        AS tokens_estimated,
       coalesce(sum(cost_usd), 0)                        AS cost_usd,
       count(*) FILTER (WHERE cost_usd IS NULL AND prompt_tokens IS NOT NULL)
                                                         AS calls_without_cost,
       coalesce(sum(latency_ms), 0)                      AS total_latency_ms,
       count(*) FILTER (WHERE status = 'error')          AS errors,
       count(*) FILTER (WHERE status = 'timeout')        AS timeouts,
       coalesce(bool_or(fallback_used), false)           AS fallback_used,
       coalesce(bool_or(is_mock), false)                 AS is_mock,
       coalesce(array_agg(DISTINCT model_requested ORDER BY model_requested), '{}') AS models
FROM llm_calls
WHERE ticket_id = %(id)s
"""

# Columns filled in by the agent and by decisions; `update_ticket` accepts only these.
UPDATABLE_COLUMNS = frozenset(
    {
        "status",
        "category",
        "confidence",
        "intent",
        "order_number",
        "order_snapshot",
        "citations",
        "tool_calls",
        "decision_summary",
        "draft_reply",
        "final_reply",
        "approval_required",
        "approval_reasons",
        "decision_action",
        "decided_by",
        "decided_at",
        "decision_note",
        "reply_status",
        "reply_error",
    }
)
_JSONB_COLUMNS = frozenset({"order_snapshot", "citations", "tool_calls", "approval_reasons"})


# Serialises capped intake (the test form) so its spend caps cannot be overshot by
# concurrent requests. Any constant works; see app/migrate.py for the others.
CAPPED_INTAKE_LOCK_ID = 7_301_007

# Agent runs of test-form tickets (new and reprocessed), from test_form_runs (migration
# 0007). Its started_at is set by the database, never by the caller.
FORM_USAGE_SQL = """
SELECT count(*) FILTER (WHERE started_at > now() - interval '1 hour') AS last_hour,
       min(started_at) FILTER (WHERE started_at > now() - interval '1 hour') AS oldest_last_hour,
       count(*) AS last_day,
       min(started_at) AS oldest_last_day,
       now() AS now
FROM test_form_runs
WHERE started_at > now() - interval '24 hours'
"""

COUNT_BY_STATUS_SQL = """
SELECT status,
       count(*) AS tickets,
       count(*) FILTER (WHERE reply_status = 'failed') AS replies_failed,
       count(*) FILTER (WHERE reply_status = 'sending'
                          AND reply_claimed_at <= now() - make_interval(mins => %(stuck)s))
           AS replies_stuck
FROM tickets
GROUP BY status
"""


class InvalidCursor(ValueError):
    """The pagination cursor was not produced by this API."""


async def insert_ticket(conn: AsyncConnection, new: NewTicket) -> Ticket | None:
    """Insert a ticket; None if one with the same message_id already exists."""
    query = sql.SQL(
        """
        INSERT INTO tickets (message_id, customer_email, customer_name, subject, body,
                             source, received_at)
        VALUES (%(message_id)s, %(customer_email)s, %(customer_name)s, %(subject)s, %(body)s,
                %(source)s, %(received_at)s)
        ON CONFLICT (message_id) DO NOTHING
        RETURNING {columns}
        """
    ).format(columns=_DETAIL_SQL)
    return await _fetch_ticket(conn, query, new.model_dump())


async def get_ticket(conn: AsyncConnection, ticket_id: UUID) -> Ticket | None:
    query = sql.SQL("SELECT {columns} FROM tickets WHERE id = %(id)s").format(columns=_DETAIL_SQL)
    return await _fetch_ticket(conn, query, {"id": ticket_id})


async def get_ticket_by_message_id(conn: AsyncConnection, message_id: str) -> Ticket | None:
    query = sql.SQL("SELECT {columns} FROM tickets WHERE message_id = %(message_id)s").format(
        columns=_DETAIL_SQL
    )
    return await _fetch_ticket(conn, query, {"message_id": message_id})


async def list_tickets(
    conn: AsyncConnection,
    filters: TicketFilters,
    limit: int,
    after: tuple[datetime, UUID] | None,
    order: TicketOrder = "newest",
) -> tuple[list[TicketSummary], str | None]:
    """Newest (or oldest) first, by received_at then id, starting after the `after`
    position. Returns the page and the cursor for the next one (None on the last page).
    """
    conditions: list[sql.Composable] = [sql.SQL("TRUE")]
    params: dict[str, Any] = {"limit": limit + 1}
    if filters.statuses:
        conditions.append(sql.SQL("status = ANY(%(statuses)s)"))
        params["statuses"] = list(filters.statuses)
    if filters.category is not None:
        conditions.append(sql.SQL("category = %(category)s"))
        params["category"] = filters.category
    if filters.approval_required is not None:
        conditions.append(sql.SQL("approval_required = %(approval_required)s"))
        params["approval_required"] = filters.approval_required
    if filters.text:
        conditions.append(sql.SQL("(subject ILIKE %(text)s OR customer_email ILIKE %(text)s)"))
        params["text"] = f"%{escape_like(filters.text)}%"
    newest_first = order == "newest"
    if after is not None:
        beyond = "<" if newest_first else ">"
        conditions.append(
            sql.SQL("(received_at, id) {} (%(after_at)s, %(after_id)s)").format(sql.SQL(beyond))
        )
        params["after_at"], params["after_id"] = after

    direction = sql.SQL("DESC" if newest_first else "ASC")
    query = sql.SQL(
        "SELECT {columns} FROM tickets WHERE {where} "
        "ORDER BY received_at {direction}, id {direction} LIMIT %(limit)s"
    ).format(columns=_SUMMARY_SQL, where=sql.SQL(" AND ").join(conditions), direction=direction)
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(query, params)
        rows = await cur.fetchall()

    items = [TicketSummary.model_validate(row) for row in rows[:limit]]
    has_more = len(rows) > limit
    next_cursor = encode_cursor(items[-1].received_at, items[-1].id, order) if has_more else None
    return items, next_cursor


async def claim_for_processing(conn: AsyncConnection, ticket_id: UUID) -> Ticket | None:
    """Move a new or failed ticket to 'processing'. None if it is in any other state.

    The status check and the update are one statement, so two workers can never both
    claim the same ticket.
    """
    query = sql.SQL(
        """
        UPDATE tickets
        SET status = 'processing', error = NULL, failure_reason = NULL, updated_at = now()
        WHERE id = %(id)s AND status IN ('received', 'failed')
        RETURNING {columns}
        """
    ).format(columns=_DETAIL_SQL)
    return await _fetch_ticket(conn, query, {"id": ticket_id})


async def release_claim(conn: AsyncConnection, ticket_id: UUID) -> None:
    """Undo `claim_for_processing` for a run that was interrupted (for example by a
    shutdown), so the next start or `process_pending` picks the ticket up again."""
    await conn.execute(
        "UPDATE tickets SET status = 'received', updated_at = now() "
        "WHERE id = %(id)s AND status = 'processing'",
        {"id": ticket_id},
    )


async def ticket_ids_to_process(
    conn: AsyncConnection, sources: Sequence[str], statuses: Sequence[str]
) -> list[UUID]:
    """Tickets from these sources in these statuses, oldest first."""
    cursor = await conn.execute(
        "SELECT id FROM tickets WHERE source = ANY(%(sources)s) AND status = ANY(%(statuses)s) "
        "ORDER BY received_at, id",
        {"sources": list(sources), "statuses": list(statuses)},
    )
    return [ticket_id for (ticket_id,) in await cursor.fetchall()]


async def update_ticket(conn: AsyncConnection, ticket_id: UUID, values: dict[str, Any]) -> None:
    """Set the given columns (and clear `error` and `failure_reason`). Column names come
    from code, not input."""
    unknown = set(values) - UPDATABLE_COLUMNS
    if unknown:
        raise ValueError(f"not updatable ticket columns: {sorted(unknown)}")
    assignments = sql.SQL(", ").join(
        sql.SQL("{} = {}").format(sql.Identifier(column), sql.Placeholder(column))
        for column in values
    )
    query = sql.SQL(
        "UPDATE tickets SET {assignments}, error = NULL, failure_reason = NULL, "
        "updated_at = now() WHERE id = %(id)s"
    ).format(assignments=assignments)
    params = {column: _adapt(column, value) for column, value in values.items()}
    await conn.execute(query, {**params, "id": ticket_id})


async def mark_for_reprocessing(conn: AsyncConnection, ticket_id: UUID, requested_by: str) -> None:
    """Record who asked to run a failed ticket again, and when."""
    await conn.execute(
        "UPDATE tickets SET reprocessed_by = %(by)s, reprocessed_at = now(), updated_at = now() "
        "WHERE id = %(id)s",
        {"id": ticket_id, "by": requested_by},
    )


async def mark_failed(
    conn: AsyncConnection,
    ticket_id: UUID,
    error: str,
    failure_reason: FailureReason | None = None,
) -> None:
    """Record a failure, with its machine-readable reason if it has one. Clears any reply,
    so nothing half-finished can be sent."""
    await conn.execute(
        """
        UPDATE tickets
        SET status = 'failed', error = %(error)s, failure_reason = %(reason)s,
            final_reply = NULL, updated_at = now()
        WHERE id = %(id)s
        """,
        {"id": ticket_id, "error": error, "reason": failure_reason},
    )


async def lock_status(
    conn: AsyncConnection, ticket_id: UUID
) -> tuple[TicketStatus, TicketSource] | None:
    """The ticket's status and source, with the row locked until the transaction ends."""
    cursor = await conn.execute(
        "SELECT status, source FROM tickets WHERE id = %(id)s FOR UPDATE", {"id": ticket_id}
    )
    row = await cursor.fetchone()
    return (row[0], row[1]) if row else None


async def lock_capped_intake(conn: AsyncConnection) -> None:
    """Hold the capped-intake lock until the transaction ends."""
    await conn.execute("SELECT pg_advisory_xact_lock(%s)", (CAPPED_INTAKE_LOCK_ID,))


async def form_usage(conn: AsyncConnection) -> FormUsage:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(FORM_USAGE_SQL)
        row = await cur.fetchone()
    if row is None:  # an aggregate always returns one row
        raise RuntimeError("the usage query returned no row")
    return FormUsage(**row)


async def record_form_run(conn: AsyncConnection, ticket_id: UUID) -> None:
    await conn.execute("INSERT INTO test_form_runs (ticket_id) VALUES (%s)", (ticket_id,))


async def count_by_status(conn: AsyncConnection, stuck_after_minutes: int) -> list[StatusCount]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(COUNT_BY_STATUS_SQL, {"stuck": stuck_after_minutes})
        rows = await cur.fetchall()
    return [StatusCount(**row) for row in rows]


async def llm_usage(conn: AsyncConnection, ticket_id: UUID) -> LLMUsage:
    """Calls, tokens, cost and latency of every LLM attempt logged for this ticket."""
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(LLM_USAGE_SQL, {"id": ticket_id})
        row = await cur.fetchone()
    return LLMUsage.model_validate(row)


async def current_chunk_hashes(
    conn: AsyncConnection, chunk_ids: Sequence[str], embedding_model: str
) -> dict[str, str]:
    """The current content hash of each still-indexed chunk."""
    cursor = await conn.execute(
        "SELECT id, content_hash FROM policy_chunks "
        "WHERE id = ANY(%(ids)s) AND embedding_model = %(model)s",
        {"ids": list(chunk_ids), "model": embedding_model},
    )
    return {str(chunk_id): str(content_hash) for chunk_id, content_hash in await cursor.fetchall()}


# --- Helpers --------------------------------------------------------------------------


async def _fetch_ticket(
    conn: AsyncConnection, query: sql.Composed, params: dict[str, Any]
) -> Ticket | None:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(query, params)
        row = await cur.fetchone()
    return Ticket.model_validate(row) if row else None


def _adapt(column: str, value: Any) -> Any:
    return Jsonb(value) if column in _JSONB_COLUMNS and value is not None else value


def escape_like(text: str) -> str:
    """Make %, _ and the escape character itself match literally in LIKE patterns."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def encode_cursor(received_at: datetime, ticket_id: UUID, order: TicketOrder = "newest") -> str:
    """An opaque position in the list. A cursor for the oldest-first order says so, and
    is refused for the other order (it would skip or repeat tickets)."""
    position: list[str] = [received_at.isoformat(), str(ticket_id)]
    if order == "oldest":
        position.append("oldest")
    raw = json.dumps(position).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str, order: TicketOrder = "newest") -> tuple[datetime, UUID]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        received_at, ticket_id, *rest = json.loads(base64.urlsafe_b64decode(padded))
        cursor_order = "oldest" if rest == ["oldest"] else "newest" if not rest else None
        if cursor_order != order:
            raise ValueError("the cursor belongs to another sort order")
        return datetime.fromisoformat(received_at), UUID(ticket_id)
    except (binascii.Error, ValueError, TypeError) as error:
        raise InvalidCursor("invalid cursor") from error
