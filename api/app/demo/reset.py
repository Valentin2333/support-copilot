"""Reset the public demo: delete every ticket and what was derived from it, then re-seed.

The API runs this every day at DEMO_RESET_HOUR_UTC when DEMO_MODE is true
(app/demo/scheduler.py). By hand: `uv run python -m app.demo.reset` (on the running stack
`docker compose exec api python -m app.demo.reset`). It refuses to run unless DEMO_MODE is
true or `--force` is given, and refuses a real model unless `--allow-real-llm` is given.
See docs/runbooks/demo.md.

What it deletes, in one transaction (`delete_demo_data`):

- every ticket;
- LangGraph's checkpoints (every thread is a ticket: thread_id = ticket id);
- the ticket-linked rows of the LLM call log, except today's real calls: those still count
  against the daily LLM budget, so they stay (without their ticket). Deleting them would
  let every reset hand out a fresh budget;
- test-form runs older than 24 hours. Newer ones stay (without their ticket) so the test
  form's rolling caps keep counting across the reset (migration 0008);
- every weekly report (they list ticket ids). The reports that are due are regenerated
  from the new data after the seed, if REPORTS_ENABLED.

Then the demo seed (app/tickets/seed_demo.py) creates and processes the demo tickets
again. The seed cannot share the delete's transaction (the agent uses its own
connections), so a seed that fails half-way leaves some demo tickets missing; it is
idempotent, so the next reset or a run of this command completes it.

Two instances never reset at the same time: a session-level Postgres advisory lock is held
on a connection of its own from before the delete until after the seed, and an instance
that cannot take it skips the run.
"""

import argparse
import asyncio
import logging
import sys
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import LiteralString

import psycopg
from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from app.agent.factory import create_ticket_agent
from app.agent.graph import TicketAgent
from app.analytics.scheduler import run_nightly_reports
from app.config import Settings, get_settings
from app.db import create_pool
from app.llm.call_log import PostgresCallLog, llm_call_logging
from app.llm.daily_budget import PostgresSpendLedger, daily_budget
from app.orders.provider import SeedOrdersProvider
from app.tickets.seed_demo import MAX_EXTRA, seed_tickets

logger = logging.getLogger(__name__)

# Any constant works; it only has to be the same for every API instance. (See
# app/migrate.py and app/analytics/scheduler.py for the others.)
DEMO_RESET_LOCK_ID = 7_301_009
CONNECT_TIMEOUT_S = 10
# A stuck statement or a row lock held by a running request cannot stall the reset.
DELETE_TIMEOUTS: tuple[LiteralString, ...] = (
    "SET LOCAL statement_timeout = '60s'",
    "SET LOCAL lock_timeout = '10s'",
)

DELETE_STATEMENTS: tuple[LiteralString, ...] = (
    "DELETE FROM checkpoint_writes",
    "DELETE FROM checkpoint_blobs",
    "DELETE FROM checkpoints",
    # Today's real calls stay: the daily LLM budget counts them (app/llm/daily_budget.py).
    "DELETE FROM llm_calls WHERE ticket_id IS NOT NULL AND (is_mock OR created_at < "
    "date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC')",
    "DELETE FROM test_form_runs WHERE started_at <= now() - interval '24 hours'",
    # The llm_calls and test_form_runs rows kept above lose their ticket (ON DELETE SET NULL).
    "DELETE FROM tickets",
    "DELETE FROM weekly_reports",
)


class ResetNotAllowed(RuntimeError):
    """DEMO_MODE is false and the reset was not forced."""


@dataclass(frozen=True)
class ResetResult:
    ran: bool  # False: another instance holds the lock, nothing was done
    deleted_tickets: int = 0
    seeded_tickets: int | None = None  # None: the seed was skipped
    reports: list[date] = field(default_factory=list)


async def reset_demo(
    settings: Settings,
    pool: AsyncConnectionPool,
    agent: TicketAgent,
    *,
    seed: bool,
    force: bool,
    extra: int = 0,
) -> ResetResult:
    """Delete the demo data and, if `seed`, re-seed it. Refuses (ResetNotAllowed) unless
    DEMO_MODE is true or `force` (the command's --force). The caller installs the call
    log and the daily budget."""
    if not settings.demo_mode and not force:
        raise ResetNotAllowed("DEMO_MODE is not true: the demo reset deletes every ticket")
    async with await psycopg.AsyncConnection.connect(
        settings.database_url, autocommit=True, connect_timeout=CONNECT_TIMEOUT_S
    ) as lock_conn:
        # Session-level: held until this connection closes, seed included.
        if not await try_reset_lock(lock_conn):
            logger.info("Demo reset skipped: another instance is running it")
            return ResetResult(ran=False)
        deleted = await delete_demo_data(lock_conn)
        logger.info("Demo reset: deleted %d tickets and their derived data", deleted)
        seeded = await seed_demo(pool, agent, settings, extra) if seed else None
        reports = await regenerate_reports(pool, settings)
    return ResetResult(ran=True, deleted_tickets=deleted, seeded_tickets=seeded, reports=reports)


async def try_reset_lock(conn: AsyncConnection) -> bool:
    cursor = await conn.execute("SELECT pg_try_advisory_lock(%s)", (DEMO_RESET_LOCK_ID,))
    row = await cursor.fetchone()
    return bool(row and row[0])


async def delete_demo_data(conn: AsyncConnection) -> int:
    """Everything in the module docstring's list, all or nothing. Returns the number of
    tickets deleted."""
    async with conn.transaction():
        for statement in DELETE_TIMEOUTS:
            await conn.execute(statement)
        cursor = await conn.execute("SELECT count(*) FROM tickets")
        row = await cursor.fetchone()
        for statement in DELETE_STATEMENTS:
            await conn.execute(statement)
    return int(row[0]) if row else 0


async def seed_demo(
    pool: AsyncConnectionPool, agent: TicketAgent, settings: Settings, extra: int
) -> int:
    results = await seed_tickets(pool, agent, extra=extra, demo_mode=settings.demo_mode)
    logger.info("Demo reset: seeded %d demo tickets", len(results))
    return len(results)


async def regenerate_reports(pool: AsyncConnectionPool, settings: Settings) -> list[date]:
    """The due weekly reports, from the new data (nothing if reports are turned off)."""
    if not settings.reports_enabled:
        return []
    return await run_nightly_reports(pool, datetime.now(UTC), grace_days=settings.report_grace_days)


def seed_allowed(settings: Settings, allow_real_llm: bool) -> bool:
    """The seed runs the agent: free in mock mode, paid with a real model."""
    return settings.llm_mock or allow_real_llm


# --- The command ---------------------------------------------------------------------


async def reset_from_command(settings: Settings, extra: int, *, force: bool) -> ResetResult:
    """`reset_demo` with a pool and agent of its own, the call log and the daily budget."""
    pool = create_pool(settings.database_url)
    await pool.open(wait=True, timeout=10)
    try:
        agent = create_ticket_agent(pool, settings, SeedOrdersProvider())
        ledger = PostgresSpendLedger(pool)
        async with llm_call_logging(PostgresCallLog(pool), settings), daily_budget(ledger):
            return await reset_demo(settings, pool, agent, seed=True, force=force, extra=extra)
    finally:
        await pool.close()


def refusal(settings: Settings, args: argparse.Namespace) -> str | None:
    """Why the command must not run, or None."""
    if not settings.demo_mode and not args.force:
        return (
            "DEMO_MODE is not true: this deletes every ticket. Pass --force to reset "
            "this database anyway."
        )
    if not seed_allowed(settings, args.allow_real_llm):
        return "LLM_MOCK is false: pass --allow-real-llm to re-seed the demo with it."
    return None


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--force", action="store_true", help="reset even though DEMO_MODE is not true"
    )
    parser.add_argument(
        "--allow-real-llm", action="store_true", help="re-seed with the real model (costs money)"
    )
    parser.add_argument(
        "--extra",
        type=int,
        default=0,
        metavar="N",
        help=f"also seed N generated tickets, like seed_demo --extra (0 to {MAX_EXTRA})",
    )
    args = parser.parse_args()
    if not 0 <= args.extra <= MAX_EXTRA:
        parser.error(f"--extra must be between 0 and {MAX_EXTRA}")
    settings = get_settings()
    reason = refusal(settings, args)
    if reason:
        sys.exit(reason)

    loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    resetting = reset_from_command(settings, args.extra, force=args.force)
    result = asyncio.run(resetting, loop_factory=loop_factory)
    if not result.ran:
        sys.exit("Another process is resetting the demo right now; nothing was done.")
    logger.info(
        "Demo reset done: %d tickets deleted, %s seeded, %d weekly reports regenerated",
        result.deleted_tickets,
        result.seeded_tickets,
        len(result.reports),
    )


if __name__ == "__main__":
    main()
