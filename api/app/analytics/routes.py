"""`GET /reports/weekly`: stored weekly reports, for the dashboard."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated, Any

import psycopg
from fastapi import APIRouter, HTTPException, Query, Request, status
from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool, PoolTimeout

from app.analytics.models import WeeklyReport, WeeklyReportSummary
from app.analytics.store import get_report, list_reports
from app.auth.dashboard import DASHBOARD_ACCESS, DASHBOARD_RESPONSES

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/reports/weekly",
    tags=["reports"],
    dependencies=[DASHBOARD_ACCESS],
    responses=DASHBOARD_RESPONSES,
)

POOL_TIMEOUT_SECONDS = 5.0
UNAVAILABLE: dict[int | str, dict[str, Any]] = {
    status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "Database unavailable"}
}


@router.get("", responses=UNAVAILABLE)
async def list_weekly_reports(
    request: Request,
    limit: Annotated[int, Query(ge=1, le=104, description="Most recent weeks first")] = 26,
) -> list[WeeklyReportSummary]:
    """Which weeks have a report, newest first."""
    async with database(request) as conn:
        return await list_reports(conn, limit)


@router.get(
    "/{week_start}",
    responses={
        **UNAVAILABLE,
        status.HTTP_404_NOT_FOUND: {"description": "No report for that week"},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"description": "Not a Monday"},
    },
)
async def get_weekly_report(request: Request, week_start: date) -> WeeklyReport:
    """One week's metrics and its rendered markdown. `week_start` is a Monday (UTC)."""
    if week_start.weekday() != 0:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail="week_start must be a Monday"
        )
    async with database(request) as conn:
        report = await get_report(conn, week_start)
    if report is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="no report for that week")
    return report


@asynccontextmanager
async def database(request: Request) -> AsyncIterator[AsyncConnection]:
    pool: AsyncConnectionPool = request.app.state.pool
    try:
        async with pool.connection(timeout=POOL_TIMEOUT_SECONDS) as conn:
            yield conn
    except (PoolTimeout, psycopg.Error) as error:
        logger.warning("Weekly report request failed on the database: %s", type(error).__name__)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="reports are unavailable: database error"
        ) from error
