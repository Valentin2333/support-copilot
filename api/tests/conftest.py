import asyncio
import os
import sys

import psycopg
import pytest

from app.config import get_settings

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
