"""Nightly weekly reports, run inside the API process (docs/adr/0006-analytics-and-baseline.md).

Every day at REPORT_HOUR_UTC the job regenerates the current (partial) week and, when
the previous week's stored report is not final yet (on Mondays, or after a night the API
was down), finalises that one too.

- Several API instances: the job takes a transaction-level Postgres advisory lock and
  skips the night if another instance holds it.
- Failures are logged by exception class only and never stop the loop or the API.
- Shutdown cancels the sleeping or running task and waits for it.

The loop (`WeeklyReportScheduler`) knows nothing about the database; the job
(`run_nightly_reports`) knows nothing about time. Tests drive the loop with a fake clock.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import UTC, date, datetime, time, timedelta

from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from app.analytics.service import generate_weekly_report
from app.analytics.weeks import WeekWindow, week_containing

logger = logging.getLogger(__name__)

# Any constant works; it only has to be the same for every API instance. (Migrations use
# 7_301_001; see app/migrate.py.)
REPORT_LOCK_ID = 7_301_006
POOL_TIMEOUT_S = 30.0

Clock = Callable[[], datetime]
Sleep = Callable[[float], Awaitable[None]]
NightlyJob = Callable[[datetime], Awaitable[list[date]]]

IS_FINAL_SQL = "SELECT is_complete FROM weekly_reports WHERE week_start = %(week_start)s"


def utc_now() -> datetime:
    return datetime.now(UTC)


def next_run_at(now: datetime, hour_utc: int) -> datetime:
    """The next REPORT_HOUR_UTC strictly after `now`."""
    now = now.astimezone(UTC)
    today = datetime.combine(now.date(), time(hour=hour_utc), UTC)
    return today if now < today else today + timedelta(days=1)


class WeeklyReportScheduler:
    def __init__(
        self,
        job: NightlyJob,
        *,
        hour_utc: int,
        clock: Clock = utc_now,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self.job = job
        self.hour_utc = hour_utc
        self.clock = clock
        self.sleep = sleep
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self.run_forever(), name="weekly-report-scheduler")

    async def close(self) -> None:
        task, self._task = self._task, None
        if task is None:
            return
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task

    async def run_forever(self) -> None:
        while True:
            target = next_run_at(self.clock(), self.hour_utc)
            # Loop, because a timer can fire a little early (the event loop's monotonic
            # clock and the wall clock drift); an early run would repeat a minute later.
            while (now := self.clock()) < target:
                await self.sleep((target - now).total_seconds())
            await self.run_once()

    async def run_once(self) -> list[date]:
        """Run the job now. Never raises, except for cancellation."""
        try:
            weeks = await self.job(self.clock())
        except Exception as error:
            # Class only: a message could carry connection details.
            logger.warning("Weekly report job failed: %s", type(error).__name__)
            return []
        if weeks:
            logger.info("Weekly reports generated: %s", ", ".join(map(str, weeks)))
        return weeks


async def run_nightly_reports(pool: AsyncConnectionPool, now: datetime) -> list[date]:
    """Generate the reports that are due. Returns their week starts ([] if another
    instance holds the lock)."""
    async with pool.connection(timeout=POOL_TIMEOUT_S) as conn, conn.transaction():
        if not await try_report_lock(conn):
            logger.info("Weekly report job skipped: another instance is running it")
            return []
        done: list[date] = []
        for window in await weeks_due(conn, now):
            await generate_weekly_report(conn, window, now)
            done.append(window.start)
        return done


async def try_report_lock(conn: AsyncConnection) -> bool:
    """Held until the transaction ends."""
    cur = await conn.execute("SELECT pg_try_advisory_xact_lock(%s)", (REPORT_LOCK_ID,))
    row = await cur.fetchone()
    return bool(row and row[0])


async def weeks_due(conn: AsyncConnection, now: datetime) -> list[WeekWindow]:
    current = week_containing(now)
    previous = current.previous
    cur = await conn.execute(IS_FINAL_SQL, {"week_start": previous.start})
    row = await cur.fetchone()
    previous_is_final = bool(row and row[0])
    return [current] if previous_is_final else [previous, current]
