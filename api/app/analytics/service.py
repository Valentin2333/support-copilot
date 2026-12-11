"""Generate one week's report: extract, transform, render and store, in one transaction."""

from datetime import UTC, datetime

from psycopg import AsyncConnection

from app.analytics.extract import extract_week
from app.analytics.models import WeeklyMetrics
from app.analytics.render import render_markdown
from app.analytics.store import save_report
from app.analytics.transform import build_metrics
from app.analytics.weeks import WeekWindow


async def generate_weekly_report(
    conn: AsyncConnection, window: WeekWindow, now: datetime | None = None
) -> tuple[WeeklyMetrics, str]:
    """Build the report for `window` and replace its stored row. Returns metrics and markdown.

    Runs inside a transaction (a savepoint if the caller already has one), so readers see
    the old report or the new one, never half of it.
    """
    generated_at = (now or datetime.now(UTC)).astimezone(UTC)
    async with conn.transaction():
        data = await extract_week(conn, window)
        metrics = build_metrics(
            data.tickets,
            data.calls,
            previous_week_tickets=data.previous_week_tickets,
            window=window,
            generated_at=generated_at,
        )
        markdown = render_markdown(metrics)
        await save_report(conn, metrics, markdown)
    return metrics, markdown
