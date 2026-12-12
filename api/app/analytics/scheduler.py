"""Nightly weekly reports, run inside the API process (docs/adr/0006-analytics-and-baseline.md).

The job runs once shortly after the API starts and then every day at REPORT_HOUR_UTC.
Each run regenerates the weeks `due_weeks` picks (app/analytics/weeks.py): the current
week, every past week still within REPORT_GRACE_DAYS of its end, and any stored report
not closed yet. A week past its grace period is regenerated one last time, marked
complete, and left alone after that. Running it more often than planned is harmless.

- Several API instances: the job takes a transaction-level Postgres advisory lock and
  skips the run if another instance holds it.
- All or nothing: every week of a run is written in one transaction. If one week fails,
  none is saved (the current week keeps its previous report too) and the next run
  retries them all.
- Bounded: the whole job has a deadline (`JOB_TIMEOUT_S`) and each SQL statement a
  timeout (`STATEMENT_TIMEOUT`), so a stuck query cannot hold the lock for long.
- Failures never stop the loop or the API. Database errors are logged with their class
  and SQLSTATE only (their messages can quote row values or connection details); other
  errors are bugs in our code and are logged with their traceback.
- Shutdown cancels the sleeping or running task and waits for it.

The loop (`WeeklyReportScheduler`) knows nothing about the database; the job
(`run_nightly_reports`) knows nothing about time. Tests drive the loop with a fake clock.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from datetime import UTC, date, datetime, time, timedelta

import psycopg
from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from app.analytics.service import generate_weekly_report
from app.analytics.store import unclosed_weeks
from app.analytics.weeks import due_weeks

logger = logging.getLogger(__name__)

# Any constant works; it only has to be the same for every API instance. (Migrations use
# 7_301_001; see app/migrate.py.)
REPORT_LOCK_ID = 7_301_006
POOL_TIMEOUT_S = 30.0
STARTUP_DELAY_S = 60.0  # let the API finish starting and migrations settle first
JOB_TIMEOUT_S = 300.0
STATEMENT_TIMEOUT = "SET LOCAL statement_timeout = '60s'"

Clock = Callable[[], datetime]
Sleep = Callable[[float], Awaitable[None]]
NightlyJob = Callable[[datetime], Awaitable[list[date]]]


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
        startup_delay_s: float = STARTUP_DELAY_S,
        job_timeout_s: float = JOB_TIMEOUT_S,
    ) -> None:
        self.job = job
        self.hour_utc = hour_utc
        self.clock = clock
        self.sleep = sleep
        self.startup_delay_s = startup_delay_s
        self.job_timeout_s = job_timeout_s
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
        # Once soon after start-up, so a report missed while the API was down is not
        # left waiting until the next night.
        await self.sleep_until(self.clock() + timedelta(seconds=self.startup_delay_s))
        await self.run_once()
        while True:
            await self.sleep_until(next_run_at(self.clock(), self.hour_utc))
            await self.run_once()

    async def sleep_until(self, target: datetime) -> None:
        # Loop, because a timer can fire a little early (the event loop's monotonic
        # clock and the wall clock drift); an early run would repeat a minute later.
        while (now := self.clock()) < target:
            await self.sleep((target - now).total_seconds())

    async def run_once(self) -> list[date]:
        """Run the job now. Never raises, except for cancellation."""
        try:
            async with asyncio.timeout(self.job_timeout_s):
                weeks = await self.job(self.clock())
        except TimeoutError:
            logger.warning("Weekly report job timed out after %.0f s", self.job_timeout_s)
            return []
        except psycopg.Error as error:
            logger.warning(
                "Weekly report job failed on the database: %s (SQLSTATE %s)",
                type(error).__name__,
                error.sqlstate or "none",
            )
            return []
        except Exception:
            logger.warning("Weekly report job failed", exc_info=True)
            return []
        if weeks:
            logger.info("Weekly reports generated: %s", ", ".join(map(str, weeks)))
        return weeks


async def run_nightly_reports(
    pool: AsyncConnectionPool, now: datetime, *, grace_days: int
) -> list[date]:
    """Generate the reports that are due, all in one transaction (all or nothing).
    Returns their week starts ([] if another instance holds the lock)."""
    async with pool.connection(timeout=POOL_TIMEOUT_S) as conn, conn.transaction():
        await conn.execute(STATEMENT_TIMEOUT)
        if not await try_report_lock(conn):
            logger.info("Weekly report job skipped: another instance is running it")
            return []
        done: list[date] = []
        for window in due_weeks(now, grace_days, await unclosed_weeks(conn)):
            await generate_weekly_report(conn, window, grace_days=grace_days, now=now)
            done.append(window.start)
        return done


async def try_report_lock(conn: AsyncConnection) -> bool:
    """Held until the transaction ends."""
    cur = await conn.execute("SELECT pg_try_advisory_xact_lock(%s)", (REPORT_LOCK_ID,))
    row = await cur.fetchone()
    return bool(row and row[0])
