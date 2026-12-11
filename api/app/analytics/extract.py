"""Extract: one week of tickets and LLM calls, as raw psycopg rows turned into DataFrames.

Only the columns the report needs are selected (see `TICKET_COLUMNS` and `CALL_COLUMNS`
in app/analytics/transform.py): never subject, body, names or email addresses.
"""

from dataclasses import dataclass
from typing import Any, LiteralString

import pandas as pd
from psycopg import AsyncConnection
from psycopg.rows import dict_row

from app.analytics.transform import calls_frame, tickets_frame
from app.analytics.weeks import WeekWindow

TICKETS_SQL = """
SELECT id, status, category, source, received_at, created_at, decided_at,
       decision_action, approval_reasons, reply_status
FROM tickets
WHERE received_at >= %(since)s AND received_at < %(until)s
"""

CALLS_SQL = """
SELECT ticket_id, purpose, model_requested, prompt_tokens, completion_tokens, total_tokens,
       cost_usd, latency_ms, status, fallback_used, is_mock, created_at
FROM llm_calls
WHERE created_at >= %(since)s AND created_at < %(until)s
"""

TICKET_COUNT_SQL = """
SELECT count(*) AS n
FROM tickets
WHERE received_at >= %(since)s AND received_at < %(until)s
"""


@dataclass(frozen=True)
class WeekData:
    tickets: pd.DataFrame
    calls: pd.DataFrame
    previous_week_tickets: int


async def extract_week(conn: AsyncConnection, window: WeekWindow) -> WeekData:
    params = window_params(window)
    previous = await fetch_all(conn, TICKET_COUNT_SQL, window_params(window.previous))
    return WeekData(
        tickets=tickets_frame(await fetch_all(conn, TICKETS_SQL, params)),
        calls=calls_frame(await fetch_all(conn, CALLS_SQL, params)),
        previous_week_tickets=int(previous[0]["n"]),
    )


def window_params(window: WeekWindow) -> dict[str, Any]:
    return {"since": window.since, "until": window.until}


async def fetch_all(
    conn: AsyncConnection, query: LiteralString, params: dict[str, Any]
) -> list[dict[str, Any]]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(query, params)
        return await cur.fetchall()
