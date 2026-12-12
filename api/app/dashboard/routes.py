"""`GET /dashboard/config`: the API settings the dashboard shows or adapts to.

Only values that are safe to show an operator: never secrets, URLs or model names.
"""

import logging
from datetime import datetime

import psycopg
from fastapi import APIRouter, Request
from psycopg_pool import AsyncConnectionPool, PoolTimeout
from pydantic import BaseModel, Field

from app.analytics.scheduler import next_run_at, utc_now
from app.auth.dashboard import DASHBOARD_ACCESS, DASHBOARD_RESPONSES
from app.config import Settings
from app.llm.daily_budget import DailySpend, is_budget_reached, next_budget_reset, spent_today

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/dashboard",
    tags=["dashboard"],
    dependencies=[DASHBOARD_ACCESS],
    responses=DASHBOARD_RESPONSES,
)

POOL_TIMEOUT_S = 2.0


class LLMBudget(BaseModel):
    """The daily LLM budget (LLM_DAILY_BUDGET_USD) and today's spend against it."""

    daily_budget_usd: float = Field(description="0 allows no real LLM call at all.")
    applies: bool = Field(description="False in mock mode: mock calls cost nothing.")
    spent_today_usd: float | None = Field(
        description="Real calls since 00:00 UTC: known costs plus an estimate for calls "
        "without a known price. Null in mock mode (not read) or when the database could "
        "not be read."
    )
    unpriced_calls_today: int | None = Field(
        description="Calls counted at the estimate because their price is unknown. Null "
        "when spent_today_usd is."
    )
    reached: bool | None = Field(
        description="True: real LLM calls are refused until resets_at. Always false in mock "
        "mode; null when the database could not be read."
    )
    resets_at: datetime = Field(description="The next 00:00 UTC.")


class DashboardConfig(BaseModel):
    auto_approve_threshold: float = Field(
        description="Classification confidence below this always goes to a person."
    )
    llm_mock: bool = Field(description="True: answers are deterministic mock output.")
    test_form_max_per_hour: int = Field(description="Test-form tickets allowed per hour.")
    test_form_max_per_day: int = Field(description="Test-form tickets allowed per 24 hours.")
    demo_mode: bool = Field(
        description="True: the API never emails a reply and resets the demo data daily."
    )
    demo_reset_at: datetime | None = Field(
        description="The next daily demo reset (UTC). Null unless demo_mode."
    )
    llm_budget: LLMBudget


@router.get("/config")
async def dashboard_config(request: Request) -> DashboardConfig:
    settings: Settings = request.app.state.settings
    now = utc_now()
    reset_at = next_run_at(now, settings.demo_reset_hour_utc) if settings.demo_mode else None
    return DashboardConfig(
        auto_approve_threshold=settings.auto_approve_threshold,
        llm_mock=settings.llm_mock,
        test_form_max_per_hour=settings.test_form_max_per_hour,
        test_form_max_per_day=settings.test_form_max_per_day,
        demo_mode=settings.demo_mode,
        demo_reset_at=reset_at,
        llm_budget=llm_budget(settings, await spend_if_metered(request, settings), now),
    )


async def spend_if_metered(request: Request, settings: Settings) -> DailySpend | None:
    """Today's spend in real mode. Mock mode spends nothing, so it does not query: the
    dashboard polls this endpoint, and a demo deployment's sign-in page loads it too."""
    if settings.llm_mock:
        return None
    return await read_spend(request.app.state.pool)


async def read_spend(pool: AsyncConnectionPool) -> DailySpend | None:
    """Today's spend, or None if the database cannot be read: the rest of the config is
    still useful to the dashboard then."""
    try:
        async with pool.connection(timeout=POOL_TIMEOUT_S) as conn:
            return await spent_today(conn)
    except (PoolTimeout, psycopg.Error) as error:
        logger.warning("Could not read today's LLM spend: %s", type(error).__name__)
        return None


def llm_budget(settings: Settings, spend: DailySpend | None, now: datetime) -> LLMBudget:
    return LLMBudget(
        daily_budget_usd=settings.llm_daily_budget_usd,
        applies=not settings.llm_mock,
        spent_today_usd=None if spend is None else round(spend.counted_usd, 6),
        unpriced_calls_today=None if spend is None else spend.unpriced_calls,
        reached=budget_reached(settings, spend),
        resets_at=next_budget_reset(now),
    )


def budget_reached(settings: Settings, spend: DailySpend | None) -> bool | None:
    if settings.llm_mock:
        return False  # mock calls are never refused
    if spend is None:
        return None
    return is_budget_reached(settings, spend)
