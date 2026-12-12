"""FastAPI application: wiring, lifespan, health endpoints and routers."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date, datetime

from fastapi import FastAPI, Request, Response, status
from psycopg_pool import AsyncConnectionPool

from app.agent.factory import create_ticket_agent
from app.agent.graph import TicketAgent
from app.analytics.routes import router as reports_router
from app.analytics.scheduler import WeeklyReportScheduler, run_nightly_reports
from app.auth.dashboard import TOKEN_VARIABLE, dashboard_token
from app.config import Settings, get_settings
from app.dashboard.routes import router as dashboard_router
from app.db import create_pool
from app.demo.reset import ResetResult, reset_demo, seed_allowed
from app.demo.scheduler import DemoResetScheduler
from app.health import LivenessResponse, ReadinessResponse, check_readiness
from app.intake.routes import router as intake_router
from app.intake.runner import IntakeRunner
from app.intake.signing import MIN_SECRET_CHARS, SECRET_VARIABLES, signing_secret
from app.llm.call_log import PostgresCallLog, llm_call_logging
from app.llm.daily_budget import PostgresSpendLedger, daily_budget
from app.orders.provider import OrdersProvider, SeedOrdersProvider
from app.orders.routes import router as mock_shopify_router
from app.outbox.routes import router as outbox_router
from app.rag.routes import router as policies_router
from app.stats.routes import router as stats_router
from app.tickets.routes import router as tickets_router

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None, orders_provider: OrdersProvider | None = None
) -> FastAPI:
    settings = settings or get_settings()
    orders = orders_provider or SeedOrdersProvider()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        pool = create_pool(settings.database_url)
        # wait=False: the API starts even if the database is down;
        # /health/ready reports it until the pool can connect.
        await pool.open(wait=False)
        app.state.pool = pool
        app.state.agent = create_ticket_agent(pool, settings, orders)
        runner = IntakeRunner(
            pool,
            app.state.agent,
            settings.intake_max_concurrency,
            demo_mode=settings.demo_mode,
        )
        app.state.intake = runner
        warn_if_signing_is_off(settings)
        warn_if_dashboard_access_is_off(settings)
        log_demo_mode(settings)
        try:
            # Every LLM call made while the API runs is logged to llm_calls, and every
            # real one first checks the daily LLM budget against that log. Everything
            # that can make LLM calls (the runner, the demo reset's seed) starts inside
            # this block and is stopped before it ends, so no call runs unlogged or
            # unbudgeted while the API shuts down.
            async with (
                llm_call_logging(PostgresCallLog(pool), settings),
                daily_budget(PostgresSpendLedger(pool)),
            ):
                reports = start_report_scheduler(settings, pool)
                app.state.report_scheduler = reports
                demo_reset = start_demo_reset_scheduler(settings, pool, app.state.agent)
                app.state.demo_reset_scheduler = demo_reset
                runner.recover_in_background()
                try:
                    yield
                finally:
                    await stop_background_work(runner, reports, demo_reset)
        finally:
            await pool.close()

    # The interactive docs and the schema are for developers. In production the API is
    # reached by the dashboard's server and n8n only, so they are not served there.
    docs_on = settings.app_env != "production"
    app = FastAPI(
        title="Support Copilot API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if docs_on else None,
        redoc_url="/redoc" if docs_on else None,
        openapi_url="/openapi.json" if docs_on else None,
    )
    app.state.settings = settings
    app.state.orders_provider = orders
    app.add_api_route("/health", liveness, methods=["GET"], tags=["health"])
    app.add_api_route(
        "/health/ready",
        readiness,
        methods=["GET"],
        tags=["health"],
        responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ReadinessResponse}},
    )
    # Dashboard routers: each requires the dashboard's service token (app/auth/dashboard.py).
    app.include_router(policies_router)
    app.include_router(tickets_router)
    app.include_router(stats_router)
    app.include_router(reports_router)
    app.include_router(mock_shopify_router)
    app.include_router(dashboard_router)
    # Signed routers: each requires an HMAC signature (app/intake/signing.py).
    app.include_router(intake_router)
    app.include_router(outbox_router)
    # /health and /health/ready above are the only public routes.
    return app


def start_report_scheduler(
    settings: Settings, pool: AsyncConnectionPool
) -> WeeklyReportScheduler | None:
    """The nightly weekly-report job (docs/adr/0006-analytics-and-baseline.md)."""
    if not settings.reports_enabled:
        return None

    async def job(now: datetime) -> list[date]:
        return await run_nightly_reports(pool, now, grace_days=settings.report_grace_days)

    scheduler = WeeklyReportScheduler(job, hour_utc=settings.report_hour_utc)
    scheduler.start()
    return scheduler


async def stop_background_work(
    runner: IntakeRunner,
    *schedulers: WeeklyReportScheduler | DemoResetScheduler | None,
) -> None:
    """Stop the schedulers, then the runner. Called while the call log and the daily
    budget are still installed."""
    for scheduler in schedulers:
        if scheduler is not None:
            await scheduler.close()
    await runner.close()


def start_demo_reset_scheduler(
    settings: Settings, pool: AsyncConnectionPool, agent: TicketAgent
) -> DemoResetScheduler | None:
    """The daily demo reset (docs/adr/0009-public-demo-safeguards.md). Only in demo mode."""
    if not settings.demo_mode:
        return None
    seed = seed_allowed(settings, settings.demo_reset_allow_real_llm)

    async def job() -> ResetResult:
        return await reset_demo(settings, pool, agent, seed=seed, force=False)

    scheduler = DemoResetScheduler(job, hour_utc=settings.demo_reset_hour_utc)
    scheduler.start()
    return scheduler


def log_demo_mode(settings: Settings) -> None:
    if not settings.demo_mode:
        return
    logger.warning(
        "DEMO_MODE is on: no reply is ever emailed, and every ticket is deleted and the demo "
        "re-seeded daily at %02d:00 UTC",
        settings.demo_reset_hour_utc,
    )


def warn_if_signing_is_off(settings: Settings) -> None:
    for key, variable in SECRET_VARIABLES.items():
        if signing_secret(settings, key) is None:
            logger.warning(
                "%s is unset or shorter than %d characters: the %s endpoints answer 503 "
                "until it is set",
                variable,
                MIN_SECRET_CHARS,
                key,
            )


def warn_if_dashboard_access_is_off(settings: Settings) -> None:
    if dashboard_token(settings) is None:
        logger.warning(
            "%s is unset, shorter than %d characters or equal to a signing secret: the "
            "dashboard endpoints answer 503 until it is set",
            TOKEN_VARIABLE,
            MIN_SECRET_CHARS,
        )


async def liveness() -> LivenessResponse:
    """The process is up and serving requests. Never touches the database."""
    return LivenessResponse()


async def readiness(request: Request, response: Response) -> ReadinessResponse:
    """The API can do real work: the database is reachable and pgvector is installed."""
    pool: AsyncConnectionPool = request.app.state.pool
    result = await check_readiness(pool)
    if not result.is_ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return result


app = create_app()
