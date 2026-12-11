"""FastAPI application: wiring, lifespan, health endpoints and routers."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response, status
from psycopg_pool import AsyncConnectionPool

from app.config import Settings, get_settings
from app.db import create_pool
from app.health import LivenessResponse, ReadinessResponse, check_readiness
from app.rag.routes import router as policies_router


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        pool = create_pool(settings.database_url)
        # wait=False: the API starts even if the database is down;
        # /health/ready reports it until the pool can connect.
        await pool.open(wait=False)
        app.state.pool = pool
        try:
            yield
        finally:
            await pool.close()

    app = FastAPI(title="Support Copilot API", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.add_api_route("/health", liveness, methods=["GET"], tags=["health"])
    app.add_api_route(
        "/health/ready",
        readiness,
        methods=["GET"],
        tags=["health"],
        responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ReadinessResponse}},
    )
    app.include_router(policies_router)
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
