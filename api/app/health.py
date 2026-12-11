"""Readiness checks: can the API reach PostgreSQL, and is pgvector installed?"""

import logging
from typing import Literal

import psycopg
from psycopg_pool import AsyncConnectionPool, PoolTimeout
from pydantic import BaseModel

logger = logging.getLogger(__name__)

# How long readiness waits for a pooled connection before reporting the database as down.
READINESS_TIMEOUT_SECONDS = 2.0

PGVECTOR_INSTALLED_QUERY = "SELECT 1 FROM pg_extension WHERE extname = 'vector'"


class LivenessResponse(BaseModel):
    status: Literal["ok"] = "ok"


class ReadinessResponse(BaseModel):
    status: Literal["ok", "unavailable"]
    database: Literal["ok", "unavailable"]
    pgvector: Literal["ok", "missing", "unknown"]

    @property
    def is_ready(self) -> bool:
        return self.status == "ok"


async def check_readiness(pool: AsyncConnectionPool) -> ReadinessResponse:
    try:
        async with pool.connection(timeout=READINESS_TIMEOUT_SECONDS) as conn:
            cursor = await conn.execute(PGVECTOR_INSTALLED_QUERY)
            pgvector_installed = await cursor.fetchone() is not None
    except (PoolTimeout, psycopg.Error) as error:
        logger.warning("Readiness check: database unavailable: %s", error)
        return ReadinessResponse(status="unavailable", database="unavailable", pgvector="unknown")

    if not pgvector_installed:
        return ReadinessResponse(status="unavailable", database="ok", pgvector="missing")
    return ReadinessResponse(status="ok", database="ok", pgvector="ok")
