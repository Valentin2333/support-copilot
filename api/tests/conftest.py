import asyncio
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from app.config import get_settings
from app.llm.daily_budget import unmetered
from app.migrate import MIGRATIONS_DIR, run_migrations

# No nightly report job in tests: tests that need it drive the scheduler themselves.
os.environ.setdefault("REPORTS_ENABLED", "false")

if sys.platform == "win32":
    # psycopg's async mode cannot run on Windows' default ProactorEventLoop.
    # Production runs on Linux; this only matters when running tests on Windows.
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


@pytest.fixture(scope="session")
def database_url() -> str:
    """DATABASE_URL of a reachable PostgreSQL, or skip the test.

    In CI (the `CI` variable is set) an unreachable database fails the run instead,
    so integration tests can never be skipped silently there.
    """
    url = get_settings().database_url
    try:
        with psycopg.connect(url, connect_timeout=3):
            pass
    except psycopg.Error as error:
        first_line = str(error).strip().splitlines()[0] if str(error).strip() else ""
        reason = f"PostgreSQL not reachable at DATABASE_URL: {first_line}"
        if os.environ.get("CI"):
            pytest.fail(reason)
        pytest.skip(reason)
    return url


@pytest.fixture
def unmetered_llm() -> Iterator[None]:
    """Real-mode LLM tests run without a spend ledger (the provider is faked, nothing is
    spent), so they opt out of the daily budget's fail-closed rule, like the eval suite."""
    with unmetered():
        yield


@contextmanager
def scratch_database(database_url: str, migrations_dir: Path = MIGRATIONS_DIR) -> Iterator[str]:
    """A new, migrated database on the same server, dropped afterwards. Yields its URL.

    For tests that must see every row of a table (an outbox claim takes any pending
    reply) or that would otherwise leave sendable replies in a developer's database.
    """
    name = f"copilot_test_{uuid4().hex[:12]}"
    with psycopg.connect(database_url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        url = make_conninfo(database_url, dbname=name)
        run_migrations(url, migrations_dir)
        yield url
    finally:
        with psycopg.connect(database_url, autocommit=True) as admin:
            admin.execute(
                sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
            )
