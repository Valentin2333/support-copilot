"""The `/stats` numbers: a handful of aggregate queries, all computed in Postgres.

The window is the last `days` calendar days in UTC, today included, up to `now`.
Tickets belong to the day they arrived (`received_at`); LLM calls to the day they were
logged (`created_at`). Rates are divided in Python from the counts, so a zero
denominator becomes null instead of a division error or a misleading 0%.
"""

from datetime import UTC, datetime, time, timedelta
from typing import Any, LiteralString

from psycopg import AsyncConnection
from psycopg.rows import dict_row

from app.stats.models import (
    ApprovalStats,
    DailyPoint,
    LLMStats,
    ModelStats,
    Stats,
    StatsWindow,
    TicketStats,
)

MIN_DAYS = 1
MAX_DAYS = 90

TICKETS_BY_STATUS_SQL = """
SELECT status AS key, count(*) AS n
FROM tickets
WHERE received_at >= %(since)s AND received_at <= %(until)s
GROUP BY status
"""

TICKETS_BY_CATEGORY_SQL = """
SELECT coalesce(category, 'unclassified') AS key, count(*) AS n
FROM tickets
WHERE received_at >= %(since)s AND received_at <= %(until)s
GROUP BY 1
"""

TICKETS_BY_REPLY_STATUS_SQL = """
SELECT reply_status AS key, count(*) AS n
FROM tickets
WHERE received_at >= %(since)s AND received_at <= %(until)s
GROUP BY reply_status
"""

# Turnaround counts only decisions made by a person, from when the ticket was created.
APPROVALS_SQL = """
SELECT count(*) FILTER (WHERE decision_action = 'auto')    AS auto_approved,
       count(*) FILTER (WHERE decision_action = 'approve') AS approved,
       count(*) FILTER (WHERE decision_action = 'edit')    AS edited,
       count(*) FILTER (WHERE decision_action = 'reject')  AS rejected,
       count(*) FILTER (WHERE status = 'awaiting_approval') AS pending,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM decided_at - created_at))
           FILTER (WHERE decision_action IN ('approve', 'edit', 'reject')) AS turnaround_p50_s,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY extract(epoch FROM decided_at - created_at))
           FILTER (WHERE decision_action IN ('approve', 'edit', 'reject')) AS turnaround_p95_s
FROM tickets
WHERE received_at >= %(since)s AND received_at <= %(until)s
"""

# Shared by the totals and the per-model breakdown.
_CALL_AGGREGATES = """
       count(*)                                                    AS calls,
       count(*) FILTER (WHERE status = 'error')                    AS errors,
       count(*) FILTER (WHERE status = 'timeout')                  AS timeouts,
       count(*) FILTER (WHERE fallback_used)                       AS fallbacks,
       coalesce(sum(prompt_tokens), 0)                             AS prompt_tokens,
       coalesce(sum(completion_tokens), 0)                         AS completion_tokens,
       coalesce(sum(total_tokens), 0)                              AS total_tokens,
       coalesce(sum(cost_usd), 0)                                  AS cost_usd,
       count(*) FILTER (WHERE cost_usd IS NULL AND prompt_tokens IS NOT NULL)
                                                                   AS calls_without_cost,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms)     AS latency_p50_ms,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms)    AS latency_p95_ms
"""

# Real calls only: mock rows (zero cost, sub-millisecond latency, estimated tokens) would
# drag every rate, percentile and cost per ticket towards zero. They are counted apart.
LLM_TOTALS_SQL = f"""
SELECT {_CALL_AGGREGATES},
       count(DISTINCT ticket_id)                                   AS tickets_with_calls,
       sum(cost_usd) FILTER (WHERE ticket_id IS NOT NULL)          AS ticket_cost_usd
FROM llm_calls
WHERE created_at >= %(since)s AND created_at <= %(until)s AND NOT is_mock
"""  # noqa: S608 - a constant fragment, no input

MOCK_TOTALS_SQL = """
SELECT count(*) AS calls, coalesce(sum(total_tokens), 0) AS estimated_tokens
FROM llm_calls
WHERE created_at >= %(since)s AND created_at <= %(until)s AND is_mock
"""

LLM_BY_MODEL_SQL = f"""
SELECT model_requested AS model, provider, is_mock, {_CALL_AGGREGATES}
FROM llm_calls
WHERE created_at >= %(since)s AND created_at <= %(until)s
GROUP BY model_requested, provider, is_mock
ORDER BY calls DESC, model_requested
"""  # noqa: S608 - a constant fragment, no input

# One row per day, also for days without any data, so charts have no gaps.
DAILY_SQL = """
WITH days AS (
    SELECT generate_series(%(first_day)s::date, %(last_day)s::date, interval '1 day')::date AS day
),
ticket_days AS (
    SELECT (received_at AT TIME ZONE 'UTC')::date AS day,
           count(*) AS tickets,
           count(*) FILTER (WHERE decision_action IN ('auto', 'approve', 'edit')) AS approved,
           count(*) FILTER (WHERE decision_action IS NOT NULL) AS decided
    FROM tickets
    WHERE received_at >= %(since)s AND received_at <= %(until)s
    GROUP BY 1
),
call_days AS (
    SELECT (created_at AT TIME ZONE 'UTC')::date AS day,
           count(*) FILTER (WHERE NOT is_mock) AS llm_calls,
           count(*) FILTER (WHERE is_mock) AS mock_calls,
           coalesce(sum(cost_usd) FILTER (WHERE NOT is_mock), 0) AS cost_usd
    FROM llm_calls
    WHERE created_at >= %(since)s AND created_at <= %(until)s
    GROUP BY 1
)
SELECT days.day,
       coalesce(ticket_days.tickets, 0)   AS tickets,
       coalesce(call_days.llm_calls, 0)   AS llm_calls,
       coalesce(call_days.mock_calls, 0)  AS mock_calls,
       coalesce(call_days.cost_usd, 0)    AS cost_usd,
       ticket_days.approved,
       ticket_days.decided
FROM days
LEFT JOIN ticket_days USING (day)
LEFT JOIN call_days USING (day)
ORDER BY days.day
"""


def stats_window(days: int, now: datetime) -> StatsWindow:
    if not MIN_DAYS <= days <= MAX_DAYS:
        raise ValueError(f"days must be between {MIN_DAYS} and {MAX_DAYS}")
    first_day = now.astimezone(UTC).date() - timedelta(days=days - 1)
    return StatsWindow(days=days, since=datetime.combine(first_day, time.min, UTC), until=now)


async def collect_stats(conn: AsyncConnection, days: int, now: datetime | None = None) -> Stats:
    """Every `/stats` number for the last `days` days up to `now` (default: the current time)."""
    window = stats_window(days, now or datetime.now(UTC))
    params = {
        "since": window.since,
        "until": window.until,
        "first_day": window.since.date(),
        "last_day": window.until.astimezone(UTC).date(),
    }
    return Stats(
        window=window,
        tickets=await ticket_stats(conn, params),
        approvals=approval_stats(await _one(conn, APPROVALS_SQL, params)),
        llm=await llm_stats(conn, params),
        daily=[daily_point(row) for row in await _all(conn, DAILY_SQL, params)],
    )


async def ticket_stats(conn: AsyncConnection, params: dict[str, Any]) -> TicketStats:
    by_status = {row["key"]: row["n"] for row in await _all(conn, TICKETS_BY_STATUS_SQL, params)}
    by_category = {
        row["key"]: row["n"] for row in await _all(conn, TICKETS_BY_CATEGORY_SQL, params)
    }
    by_reply_status = {
        row["key"]: row["n"] for row in await _all(conn, TICKETS_BY_REPLY_STATUS_SQL, params)
    }
    return TicketStats(
        total=sum(by_status.values()),
        by_status=by_status,
        by_category=by_category,
        by_reply_status=by_reply_status,
    )


def approval_stats(row: dict[str, Any]) -> ApprovalStats:
    auto, approved, edited, rejected = (
        row["auto_approved"],
        row["approved"],
        row["edited"],
        row["rejected"],
    )
    by_person = approved + edited + rejected
    decided = auto + by_person
    return ApprovalStats(
        auto_approved=auto,
        approved=approved,
        edited=edited,
        rejected=rejected,
        pending=row["pending"],
        approval_rate=ratio(auto + approved + edited, decided),
        auto_approval_rate=ratio(auto, decided + row["pending"]),
        edit_rate=ratio(edited, by_person),
        rejection_rate=ratio(rejected, by_person),
        turnaround_p50_s=row["turnaround_p50_s"],
        turnaround_p95_s=row["turnaround_p95_s"],
    )


async def llm_stats(conn: AsyncConnection, params: dict[str, Any]) -> LLMStats:
    totals = await _one(conn, LLM_TOTALS_SQL, params)
    mock = await _one(conn, MOCK_TOTALS_SQL, params)
    calls = totals["calls"]
    with_calls = totals["tickets_with_calls"]
    ticket_cost = totals["ticket_cost_usd"]
    return LLMStats(
        calls=calls,
        mock_calls=mock["calls"],
        mock_estimated_tokens=mock["estimated_tokens"],
        error_rate=ratio(totals["errors"], calls),
        timeout_rate=ratio(totals["timeouts"], calls),
        fallback_rate=ratio(totals["fallbacks"], calls),
        latency_p50_ms=totals["latency_p50_ms"],
        latency_p95_ms=totals["latency_p95_ms"],
        prompt_tokens=totals["prompt_tokens"],
        completion_tokens=totals["completion_tokens"],
        total_tokens=totals["total_tokens"],
        cost_usd=totals["cost_usd"],
        calls_without_cost=totals["calls_without_cost"],
        tickets_with_calls=with_calls,
        cost_per_ticket_usd=None if ticket_cost is None else ratio(ticket_cost, with_calls),
        by_model=[
            ModelStats.model_validate(row) for row in await _all(conn, LLM_BY_MODEL_SQL, params)
        ],
    )


def daily_point(row: dict[str, Any]) -> DailyPoint:
    decided = row["decided"] or 0
    return DailyPoint(
        day=row["day"],
        tickets=row["tickets"],
        llm_calls=row["llm_calls"],
        mock_calls=row["mock_calls"],
        cost_usd=row["cost_usd"],
        approval_rate=ratio(row["approved"] or 0, decided),
    )


def ratio(part: float, whole: float) -> float | None:
    return None if not whole else float(part) / float(whole)


async def _one(
    conn: AsyncConnection, query: LiteralString, params: dict[str, Any]
) -> dict[str, Any]:
    rows = await _all(conn, query, params)
    return rows[0]


async def _all(
    conn: AsyncConnection, query: LiteralString, params: dict[str, Any]
) -> list[dict[str, Any]]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(query, params)
        return await cur.fetchall()
