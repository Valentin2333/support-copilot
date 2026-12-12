"""Process webhook tickets left in 'received' (and optionally 'failed') once, for ops.

Run with `uv run python -m app.tickets.process_pending` (or, on the running stack,
`docker compose exec api python -m app.tickets.process_pending`). The API already
processes 'received' tickets on startup; use the command when the database was down at
that moment, or after fixing whatever made a run get lost. With `--include-failed` it
also retries tickets whose run failed (for example during a model provider outage).

Only tickets that came in through the webhook (n8n, test_form) are touched; demo and
eval tickets never are. Safe to run while the API is up: each ticket is claimed
atomically, so it is never processed twice.

It refuses to run against a real model unless `--allow-real-llm` is given, because
processing the tickets would then cost money.
"""

import argparse
import asyncio
import logging
import sys
from collections import Counter

from app.agent.factory import create_ticket_agent
from app.config import Settings, get_settings
from app.db import create_pool
from app.llm.call_log import PostgresCallLog, llm_call_logging
from app.llm.daily_budget import PostgresSpendLedger, daily_budget
from app.orders.provider import SeedOrdersProvider
from app.tickets.service import process_ticket, unprocessed_webhook_tickets

logger = logging.getLogger(__name__)


async def process_pending(settings: Settings, include_failed: bool = False) -> Counter[str]:
    """Process the waiting webhook tickets, one at a time. Returns the resulting statuses."""
    pool = create_pool(settings.database_url)
    await pool.open(wait=True, timeout=10)
    try:
        # The same orders provider the API uses by default (app/main.py).
        agent = create_ticket_agent(pool, settings, SeedOrdersProvider())
        statuses: Counter[str] = Counter()
        ledger = PostgresSpendLedger(pool)
        async with llm_call_logging(PostgresCallLog(pool), settings), daily_budget(ledger):
            ticket_ids = await unprocessed_webhook_tickets(pool, include_failed=include_failed)
            for ticket_id in ticket_ids:
                ticket = await process_ticket(pool, agent, ticket_id, demo_mode=settings.demo_mode)
                statuses[ticket.status] += 1
        return statuses
    finally:
        await pool.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--include-failed",
        action="store_true",
        help="also retry webhook tickets whose run failed",
    )
    parser.add_argument(
        "--allow-real-llm", action="store_true", help="process with the real model (costs money)"
    )
    args = parser.parse_args()
    settings = get_settings()
    if not settings.llm_mock and not args.allow_real_llm:
        sys.exit("LLM_MOCK is false: pass --allow-real-llm to process tickets with it.")

    loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    statuses = asyncio.run(
        process_pending(settings, include_failed=args.include_failed), loop_factory=loop_factory
    )
    summary = ", ".join(f"{status}: {count}" for status, count in sorted(statuses.items()))
    logger.info("Processed %d tickets (%s)", statuses.total(), summary or "none were waiting")


if __name__ == "__main__":
    main()
