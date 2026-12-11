"""LangGraph's Postgres checkpointer on the app's own database.

LangGraph owns its tables (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`,
`checkpoint_migrations`) and migrates them itself; `app.migrate` calls
`setup_checkpoint_tables` after our SQL migrations. Checkpoints hold the full agent
state, including ticket text and order details: treat them like the tickets table.
"""

from typing import Any, cast

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

CONNECT_TIMEOUT_S = 10


def setup_checkpoint_tables(database_url: str) -> None:
    """Create or upgrade LangGraph's checkpoint tables. Safe to run repeatedly."""
    # autocommit: LangGraph's migrations use CREATE INDEX CONCURRENTLY, which cannot
    # run inside a transaction.
    with psycopg.connect(
        database_url, autocommit=True, row_factory=dict_row, connect_timeout=CONNECT_TIMEOUT_S
    ) as conn:
        PostgresSaver(conn).setup()


def postgres_checkpointer(pool: AsyncConnectionPool) -> AsyncPostgresSaver:
    """A checkpointer that borrows connections from the app's pool.

    The saver asks for dict rows on each cursor it opens, so the pool's default tuple
    rows are fine; the cast only satisfies its type hint. Each write commits when the
    pooled connection is returned.
    """
    return AsyncPostgresSaver(cast(Any, pool))
