"""PostgreSQL access through an async psycopg 3 connection pool (plain SQL, no ORM)."""

from psycopg_pool import AsyncConnectionPool

CONNECT_TIMEOUT_SECONDS = 5


def create_pool(database_url: str) -> AsyncConnectionPool:
    """Create a pool that is not yet open. Open it with `await pool.open(wait=False)`."""
    return AsyncConnectionPool(
        conninfo=database_url,
        min_size=1,
        max_size=10,
        open=False,
        # Validate each connection before handing it out, so a database restart
        # does not surface as an error on the next request.
        check=AsyncConnectionPool.check_connection,
        kwargs={"connect_timeout": CONNECT_TIMEOUT_SECONDS},
    )
