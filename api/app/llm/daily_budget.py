"""The daily LLM budget (LLM_DAILY_BUDGET_USD): no real LLM call once today's spend reaches it.

`check_daily_budget` runs before every real (non-mock) chat attempt and embedding batch
(`app/llm/chat.py`, `app/llm/embeddings.py`). It sums today's (UTC) cost from the call log
(`llm_calls`) and raises `DailyBudgetReached` at or over the budget, so the model is never
called. An agent run then fails like any other node failure: the ticket becomes 'failed'
with "... daily LLM budget reached (resets at 00:00 UTC)", and can be reprocessed later.

What counts (`SPENT_TODAY_SQL`):

- Real calls since 00:00 UTC. Mock calls cost nothing and are left out.
- A call with a known cost counts that cost.
- A call without a known cost is counted at `UNPRICED_CALL_ESTIMATE_USD` whenever it may
  have been billed: it succeeded (even if the provider reported no usage), it returned
  tokens, its answer was unusable (`InvalidStructuredOutput`: the call itself was paid),
  or it timed out (the provider may have finished and billed it anyway). A plain error
  (bad request, rate limit, provider down) has no tokens and is not billed, so it counts
  0; otherwise an outage would use up the day's budget without spending anything.

Where it applies: wherever a ledger is installed with `daily_budget(...)`, which is the
same places that log calls (the API for its lifetime, the demo seed and reset, and
process_pending). Anywhere else a real call fails closed (`DailyBudgetUnknown`), unless
the caller has explicitly opted out with `unmetered()`. Only the eval suite and policy
ingest do: they log no calls, so there is nothing to count against, and both are run by
an operator (the evals refuse a real model without `--allow-real-llm`).

Not a hard ceiling. The check is a read before each attempt, not a reservation, so what
is spent after the budget is reached comes from:

- calls already running at that moment: up to INTAKE_MAX_CONCURRENCY agent runs per API
  instance, a demo reset's seed (it runs outside that limit), and any number of policy
  searches (one embedding call each; they are not rate-limited);
- other processes checking at the same time: several API instances, or a CLI
  (process_pending, seed_demo, the reset) running next to the API;
- LiteLLM writing success rows from a background queue a moment after the call returns,
  so a check right after can miss the last few calls;
- rows that are never written: logging is best-effort (`record_call` swallows errors), so a
  call made while the database rejects inserts is not counted at all.

The first three each add at most one attempt per call involved, so with the default model
the overshoot is normally cents. The last is unbounded in principle, but needs the
database to refuse inserts while still answering the spend query. Serialising every call
behind a lock would make it exact, at the price of running one LLM call at a time.

If the spend cannot be read (database down), the call is refused too (fail closed):
`DailyBudgetUnknown`.
"""

import logging
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Protocol

from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from app.config import Settings
from app.llm.call_log import INVALID_OUTPUT_ERROR

logger = logging.getLogger(__name__)

# What a real call without a known cost is assumed to have cost. About five times a
# typical classify or draft call of the default (Haiku-class) model, so unknown prices
# make the budget run out early rather than late.
UNPRICED_CALL_ESTIMATE_USD = 0.01
POOL_TIMEOUT_S = 2.0

# `created_at` has an index (migration 0004); the start of today is computed once.
SPENT_TODAY_SQL = """
SELECT coalesce(sum(cost_usd), 0)::float8 AS known_usd,
       count(*) FILTER (WHERE cost_usd IS NULL
                          AND (prompt_tokens IS NOT NULL
                               OR status IN ('ok', 'timeout')
                               OR error_type = %(invalid_output)s)) AS unpriced_calls
FROM llm_calls
WHERE NOT is_mock
  AND created_at >= date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
"""


class DailyBudgetError(RuntimeError):
    """No real LLM call may be made. The message is safe to store and show."""


class DailyBudgetReached(DailyBudgetError):
    def __init__(self) -> None:
        super().__init__("daily LLM budget reached (resets at 00:00 UTC)")


class DailyBudgetUnknown(DailyBudgetError):
    def __init__(self) -> None:
        super().__init__("daily LLM budget could not be checked")


@dataclass(frozen=True)
class DailySpend:
    known_usd: float
    unpriced_calls: int

    @property
    def counted_usd(self) -> float:
        """What the budget compares: known costs plus an estimate for unpriced calls."""
        return self.known_usd + self.unpriced_calls * UNPRICED_CALL_ESTIMATE_USD


class SpendLedger(Protocol):
    """Where today's spend comes from. Production: `PostgresSpendLedger`; tests fake it."""

    async def spent_today(self) -> DailySpend: ...


class PostgresSpendLedger:
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self.pool = pool

    async def spent_today(self) -> DailySpend:
        async with self.pool.connection(timeout=POOL_TIMEOUT_S) as conn:
            return await spent_today(conn)


async def spent_today(conn: AsyncConnection) -> DailySpend:
    cursor = await conn.execute(SPENT_TODAY_SQL, {"invalid_output": INVALID_OUTPUT_ERROR})
    row = await cursor.fetchone()
    if row is None:  # an aggregate always returns one row
        raise RuntimeError("the spend query returned no row")
    return DailySpend(known_usd=float(row[0]), unpriced_calls=int(row[1]))


# --- The active ledger ---------------------------------------------------------------

_ledger: SpendLedger | None = None
_unmetered = False


@asynccontextmanager
async def daily_budget(ledger: SpendLedger) -> AsyncIterator[None]:
    """Check the daily budget against `ledger` while this block runs."""
    global _ledger  # one per process, like the call log's sink
    previous, _ledger = _ledger, ledger
    try:
        yield
    finally:
        _ledger = previous


@contextmanager
def unmetered() -> Iterator[None]:
    """Allow real calls without a ledger while this block runs: outside the budget. Only
    for operator commands that log no calls (the eval suite, policy ingest)."""
    global _unmetered
    previous, _unmetered = _unmetered, True
    try:
        yield
    finally:
        _unmetered = previous


async def check_daily_budget(settings: Settings) -> None:
    """Raise DailyBudgetReached (or DailyBudgetUnknown) if no real call may start now."""
    if settings.llm_mock:
        return
    ledger = _ledger
    if ledger is None:
        if _unmetered:
            return
        logger.warning("A real LLM call was refused: no daily budget ledger is installed")
        raise DailyBudgetUnknown
    budget = settings.llm_daily_budget_usd
    if budget <= 0:
        raise DailyBudgetReached
    try:
        spend = await ledger.spent_today()
    except Exception as error:
        # The class only: database messages can echo connection details.
        logger.warning("Could not read today's LLM spend: %s", type(error).__name__)
        raise DailyBudgetUnknown from error
    if spend.counted_usd >= budget:
        logger.warning("Daily LLM budget reached: a real LLM call was refused")
        raise DailyBudgetReached


def is_budget_reached(settings: Settings, spend: DailySpend) -> bool:
    """What `check_daily_budget` would decide for this spend. Never in mock mode."""
    if settings.llm_mock:
        return False
    return spend.counted_usd >= settings.llm_daily_budget_usd


def next_budget_reset(now: datetime) -> datetime:
    """The next 00:00 UTC strictly after `now`: when today's spend stops counting."""
    today = datetime.combine(now.astimezone(UTC).date(), time(), UTC)
    return today + timedelta(days=1)
