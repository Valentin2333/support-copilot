"""The `weekly_reports` table: one row per week; saving a week again replaces its row."""

from datetime import date
from typing import Any, LiteralString

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.analytics.models import (
    REPORT_VERSION,
    WeeklyMetrics,
    WeeklyReport,
    WeeklyReportSummary,
)

UPSERT_SQL = """
INSERT INTO weekly_reports
    (week_start, generated_at, is_complete, report_version, metrics, markdown)
VALUES (%(week_start)s, %(generated_at)s, %(is_complete)s, %(report_version)s, %(metrics)s,
        %(markdown)s)
ON CONFLICT (week_start) DO UPDATE
SET generated_at = EXCLUDED.generated_at,
    is_complete = EXCLUDED.is_complete,
    report_version = EXCLUDED.report_version,
    metrics = EXCLUDED.metrics,
    markdown = EXCLUDED.markdown
"""

LIST_SQL = """
SELECT week_start, generated_at, is_complete, report_version
FROM weekly_reports
ORDER BY week_start DESC
LIMIT %(limit)s
"""

GET_SQL = """
SELECT week_start, generated_at, is_complete, report_version, metrics, markdown
FROM weekly_reports
WHERE week_start = %(week_start)s
"""

UNCLOSED_SQL = """
SELECT week_start FROM weekly_reports WHERE NOT is_complete ORDER BY week_start
"""


async def save_report(conn: AsyncConnection, metrics: WeeklyMetrics, markdown: str) -> None:
    await conn.execute(
        UPSERT_SQL,
        {
            "week_start": metrics.week.start,
            "generated_at": metrics.week.generated_at,
            "is_complete": metrics.week.is_complete,
            "report_version": metrics.report_version,
            "metrics": Jsonb(metrics.model_dump(mode="json")),
            "markdown": markdown,
        },
    )


async def list_reports(conn: AsyncConnection, limit: int) -> list[WeeklyReportSummary]:
    rows = await _all(conn, LIST_SQL, {"limit": limit})
    return [WeeklyReportSummary.model_validate(row | outdated(row)) for row in rows]


async def get_report(conn: AsyncConnection, week_start: date) -> WeeklyReport | None:
    """The stored report. One stored by another REPORT_VERSION comes back with
    `outdated: true` and no metrics, instead of failing validation; regenerate the
    week to upgrade it."""
    rows = await _all(conn, GET_SQL, {"week_start": week_start})
    if not rows:
        return None
    row = rows[0] | outdated(rows[0])
    if row["outdated"]:
        row["metrics"] = None
    return WeeklyReport.model_validate(row)


async def unclosed_weeks(conn: AsyncConnection) -> list[date]:
    return [row["week_start"] for row in await _all(conn, UNCLOSED_SQL, {})]


def outdated(row: dict[str, Any]) -> dict[str, bool]:
    return {"outdated": row["report_version"] != REPORT_VERSION}


async def _all(
    conn: AsyncConnection, query: LiteralString, params: dict[str, Any]
) -> list[dict[str, Any]]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(query, params)
        return await cur.fetchall()
