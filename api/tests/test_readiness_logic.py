"""Unit tests for check_readiness with a fake pool: every branch, no database needed."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, cast

import pytest
from psycopg_pool import AsyncConnectionPool

from app.health import check_readiness


class FakeCursor:
    def __init__(self, row: tuple[int] | None) -> None:
        self._row = row

    async def fetchone(self) -> tuple[int] | None:
        return self._row


class FakeConnection:
    def __init__(self, row: tuple[int] | None) -> None:
        self._row = row

    async def execute(self, query: str) -> FakeCursor:
        return FakeCursor(self._row)


class FakePool:
    """Mimics the one method check_readiness uses: pool.connection(timeout=...)."""

    def __init__(self, pgvector_row: tuple[int] | None) -> None:
        self._row = pgvector_row

    @asynccontextmanager
    async def connection(self, timeout: float | None = None) -> AsyncIterator[FakeConnection]:  # noqa: ASYNC109 (mirrors the real pool signature)
        yield FakeConnection(self._row)


def as_pool(fake: FakePool) -> "AsyncConnectionPool[Any]":
    return cast("AsyncConnectionPool[Any]", fake)


@pytest.mark.asyncio
async def test_readiness_reports_missing_pgvector() -> None:
    result = await check_readiness(as_pool(FakePool(pgvector_row=None)))

    assert result.status == "unavailable"
    assert result.database == "ok"
    assert result.pgvector == "missing"
    assert not result.is_ready


@pytest.mark.asyncio
async def test_readiness_is_ok_when_pgvector_is_installed() -> None:
    result = await check_readiness(as_pool(FakePool(pgvector_row=(1,))))

    assert result.is_ready
    assert (result.database, result.pgvector) == ("ok", "ok")
