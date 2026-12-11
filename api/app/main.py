"""FastAPI application: wiring, lifespan, health endpoints and routers."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response, status
from psycopg_pool import AsyncConnectionPool

from app.agent.factory import create_ticket_agent
from app.config import Settings, get_settings
from app.db import create_pool
from app.health import LivenessResponse, ReadinessResponse, check_readiness
from app.llm.call_log import PostgresCallLog, llm_call_logging
from app.orders.provider import OrdersProvider, SeedOrdersProvider
from app.orders.routes import router as mock_shopify_router
from app.rag.routes import router as policies_router
from app.stats.routes import router as stats_router
from app.tickets.routes import router as tickets_router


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
        try:
            # Every LLM call made while the API runs is logged to llm_calls.
            async with llm_call_logging(PostgresCallLog(pool), settings):
                yield
        finally:
            await pool.close()

    app = FastAPI(title="Support Copilot API", version="0.1.0", lifespan=lifespan)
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
    app.include_router(policies_router)
    app.include_router(tickets_router)
    app.include_router(stats_router)
    app.include_router(mock_shopify_router)
    return app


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
