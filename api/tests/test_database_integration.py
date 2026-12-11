"""Integration tests against a real PostgreSQL + pgvector at DATABASE_URL.

Start one with `docker compose up -d db`. Without a reachable database these tests
are skipped locally and fail in CI.
"""

from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import create_pool
from app.health import check_readiness
from app.main import create_app
from app.migrate import run_migrations

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def migrated_database_url(database_url: str) -> str:
    run_migrations(database_url)
    return database_url


def test_migrations_install_pgvector_and_are_recorded(migrated_database_url: str) -> None:
    with psycopg.connect(migrated_database_url) as conn:
        extension = conn.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector'").fetchone()
        recorded = conn.execute(
            "SELECT 1 FROM schema_migrations WHERE filename = '0001_enable_pgvector.sql'"
        ).fetchone()

    assert extension is not None
    assert recorded is not None


def test_running_migrations_again_applies_nothing(migrated_database_url: str) -> None:
    assert run_migrations(migrated_database_url) == []


def test_failed_migration_is_rolled_back_and_not_recorded(
    migrated_database_url: str, tmp_path: Path
) -> None:
    broken = tmp_path / "9999_broken.sql"
    broken.write_text(
        "CREATE TABLE migration_rollback_probe (id int);\n"
        "SELECT * FROM table_that_does_not_exist;\n",
        encoding="utf-8",
    )

    with pytest.raises(psycopg.errors.UndefinedTable):
        run_migrations(migrated_database_url, directory=tmp_path)

    with psycopg.connect(migrated_database_url) as conn:
        probe_table = conn.execute("SELECT to_regclass('migration_rollback_probe')").fetchone()
        recorded = conn.execute(
            "SELECT 1 FROM schema_migrations WHERE filename = %s", (broken.name,)
        ).fetchone()

    assert probe_table == (None,)
    assert recorded is None


def test_readiness_endpoint_is_ok_with_migrated_database(migrated_database_url: str) -> None:
    app = create_app(Settings(database_url=migrated_database_url))
    with TestClient(app) as client:
        response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok", "pgvector": "ok"}


@pytest.mark.asyncio
async def test_check_readiness_with_real_pool(migrated_database_url: str) -> None:
    pool = create_pool(migrated_database_url)
    await pool.open(wait=True)
    try:
        result = await check_readiness(pool)
    finally:
        await pool.close()

    assert result.is_ready
