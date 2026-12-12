"""`GET /stats`: operational numbers for the dashboard."""

import logging
from typing import Annotated

import psycopg
from fastapi import APIRouter, HTTPException, Query, Request, status
from psycopg_pool import AsyncConnectionPool, PoolTimeout

from app.auth.dashboard import DASHBOARD_ACCESS, DASHBOARD_RESPONSES
from app.stats.models import Stats
from app.stats.queries import MAX_DAYS, MIN_DAYS, collect_stats

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/stats", tags=["stats"], dependencies=[DASHBOARD_ACCESS], responses=DASHBOARD_RESPONSES
)

POOL_TIMEOUT_SECONDS = 5.0


@router.get(
    "",
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "Database unavailable"}},
)
async def get_stats(
    request: Request,
    days: Annotated[
        int, Query(ge=MIN_DAYS, le=MAX_DAYS, description="Calendar days (UTC), today included")
    ] = 7,
) -> Stats:
    """Tickets, approvals, LLM calls (latency, errors, tokens, cost) and a daily series."""
    pool: AsyncConnectionPool = request.app.state.pool
    try:
        async with pool.connection(timeout=POOL_TIMEOUT_SECONDS) as conn:
            return await collect_stats(conn, days)
    except (PoolTimeout, psycopg.Error) as error:
        logger.warning("Stats request failed on the database: %s", type(error).__name__)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, detail="stats are unavailable: database error"
        ) from error
