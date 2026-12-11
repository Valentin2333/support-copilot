"""The `weekly_reports` table: one row per week; saving a week again replaces its row."""

from datetime import date
from typing import Any, LiteralString

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.analytics.models import WeeklyMetrics, WeeklyReport, WeeklyReportSummary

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
SELECT week_start, generated_at, is_complete
FROM weekly_reports
ORDER BY week_start DESC
LIMIT %(limit)s
"""

GET_SQL = """
SELECT week_start, generated_at, is_complete, metrics, markdown
FROM weekly_reports
WHERE week_start = %(week_start)s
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
    return [WeeklyReportSummary.model_validate(row) for row in rows]


async def get_report(conn: AsyncConnection, week_start: date) -> WeeklyReport | None:
    rows = await _all(conn, GET_SQL, {"week_start": week_start})
    return WeeklyReport.model_validate(rows[0]) if rows else None


async def _all(
    conn: AsyncConnection, query: LiteralString, params: dict[str, Any]
) -> list[dict[str, Any]]:
    async with conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(query, params)
        return await cur.fetchall()
