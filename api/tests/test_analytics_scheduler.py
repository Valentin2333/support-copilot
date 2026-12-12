"""The nightly report loop, driven by a fake clock (no database, no real waiting)."""

import asyncio
import logging
from datetime import UTC, date, datetime, timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.analytics.scheduler import STARTUP_DELAY_S, WeeklyReportScheduler, next_run_at
from app.config import Settings
from app.main import create_app

UNREACHABLE_DB = "postgresql://nobody:nothing@127.0.0.1:1/none"
START = datetime(2026, 12, 12, 15, 0, tzinfo=UTC)


class FakeClock:
    def __init__(self, now: datetime) -> None:
        self.now = now
        self.sleeps: list[float] = []

    def __call__(self) -> datetime:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += timedelta(seconds=seconds)


def recording_job(runs: list[datetime], stop_after: int):
    """A job that records when it ran and stands in for shutdown after `stop_after` runs."""

    async def job(now: datetime) -> list[date]:
        runs.append(now)
        if len(runs) == stop_after:
            raise asyncio.CancelledError
        return [now.date()]

    return job


def test_next_run_is_the_next_report_hour_strictly_after_now() -> None:
    assert next_run_at(datetime(2026, 12, 12, 1, 30, tzinfo=UTC), 2) == datetime(
        2026, 12, 12, 2, tzinfo=UTC
    )
    assert next_run_at(datetime(2026, 12, 12, 2, 0, tzinfo=UTC), 2) == datetime(
        2026, 12, 13, 2, tzinfo=UTC
    )
    assert next_run_at(datetime(2026, 12, 12, 23, 0, tzinfo=UTC), 0) == datetime(
        2026, 12, 13, 0, tzinfo=UTC
    )


@pytest.mark.asyncio
async def test_the_job_runs_soon_after_start_up_then_once_a_night_at_the_report_hour() -> None:
    clock = FakeClock(START)
    runs: list[datetime] = []
    scheduler = WeeklyReportScheduler(
        recording_job(runs, stop_after=4), hour_utc=2, clock=clock, sleep=clock.sleep
    )

    with pytest.raises(asyncio.CancelledError):
        await scheduler.run_forever()

    assert runs == [
        START + timedelta(seconds=STARTUP_DELAY_S),
        datetime(2026, 12, 13, 2, tzinfo=UTC),
        datetime(2026, 12, 14, 2, tzinfo=UTC),
        datetime(2026, 12, 15, 2, tzinfo=UTC),
    ]
    assert clock.sleeps == [STARTUP_DELAY_S, 11 * 3600 - STARTUP_DELAY_S, 24 * 3600, 24 * 3600]


@pytest.mark.asyncio
async def test_a_database_error_is_logged_with_its_sqlstate_only_and_the_loop_goes_on(
    caplog: pytest.LogCaptureFixture,
) -> None:
    clock = FakeClock(START)
    runs: list[datetime] = []

    async def job(now: datetime) -> list[date]:
        runs.append(now)
        if len(runs) == 1:
            error = psycopg.errors.QueryCanceled("canceling statement: password=hunter2")
            raise error
        raise asyncio.CancelledError

    scheduler = WeeklyReportScheduler(job, hour_utc=2, clock=clock, sleep=clock.sleep)
    with caplog.at_level(logging.WARNING), pytest.raises(asyncio.CancelledError):
        await scheduler.run_forever()

    assert len(runs) == 2  # the next night still ran
    assert "failed on the database: QueryCanceled (SQLSTATE 57014)" in caplog.text
    assert "hunter2" not in caplog.text


@pytest.mark.asyncio
async def test_a_bug_in_the_job_is_logged_with_its_traceback(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def job(now: datetime) -> list[date]:
        raise KeyError("volume")

    scheduler = WeeklyReportScheduler(job, hour_utc=2)

    with caplog.at_level(logging.WARNING):
        assert await scheduler.run_once() == []

    record = next(r for r in caplog.records if r.message == "Weekly report job failed")
    assert record.exc_info is not None
    assert record.exc_info[0] is KeyError


@pytest.mark.asyncio
async def test_a_job_that_runs_too_long_is_stopped(caplog: pytest.LogCaptureFixture) -> None:
    cancelled = asyncio.Event()

    async def job(now: datetime) -> list[date]:
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return []

    scheduler = WeeklyReportScheduler(job, hour_utc=2, job_timeout_s=0.05)

    with caplog.at_level(logging.WARNING):
        assert await asyncio.wait_for(scheduler.run_once(), timeout=2) == []

    assert cancelled.is_set()
    assert "Weekly report job timed out" in caplog.text


@pytest.mark.asyncio
async def test_close_cancels_a_sleeping_scheduler() -> None:
    async def job(now: datetime) -> list[date]:
        raise AssertionError("must not run")

    scheduler = WeeklyReportScheduler(job, hour_utc=2)  # real clock: sleeps a minute first
    scheduler.start()
    scheduler.start()  # a second start is a no-op
    await asyncio.sleep(0)

    await asyncio.wait_for(scheduler.close(), timeout=2)
    await scheduler.close()  # closing twice is fine


@pytest.mark.asyncio
async def test_close_cancels_a_running_job() -> None:
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def job(now: datetime) -> list[date]:
        started.set()
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return []

    clock = FakeClock(START)
    scheduler = WeeklyReportScheduler(job, hour_utc=2, clock=clock, sleep=clock.sleep)
    scheduler.start()
    await asyncio.wait_for(started.wait(), timeout=2)

    await asyncio.wait_for(scheduler.close(), timeout=2)

    assert cancelled.is_set()


@pytest.mark.asyncio
async def test_a_timer_that_fires_early_sleeps_again_instead_of_running_early() -> None:
    clock = FakeClock(datetime(2026, 12, 12, 1, 0, tzinfo=UTC))
    runs: list[datetime] = []

    async def early_sleep(seconds: float) -> None:
        clock.sleeps.append(seconds)
        clock.now += timedelta(seconds=seconds - 0.5 if seconds > 1 else seconds)

    scheduler = WeeklyReportScheduler(
        recording_job(runs, stop_after=2),
        hour_utc=2,
        clock=clock,
        sleep=early_sleep,
        startup_delay_s=0,
    )
    with pytest.raises(asyncio.CancelledError):
        await scheduler.run_forever()

    assert runs == [datetime(2026, 12, 12, 1, 0, tzinfo=UTC), datetime(2026, 12, 12, 2, tzinfo=UTC)]
    assert clock.sleeps == [3600, 0.5]


def test_the_api_starts_the_scheduler_only_when_enabled_and_stops_it_on_shutdown() -> None:
    disabled = create_app(Settings(database_url=UNREACHABLE_DB, reports_enabled=False))
    with TestClient(disabled):
        assert disabled.state.report_scheduler is None

    enabled = create_app(Settings(database_url=UNREACHABLE_DB, reports_enabled=True))
    with TestClient(enabled):
        scheduler = enabled.state.report_scheduler
        assert isinstance(scheduler, WeeklyReportScheduler)
        task = scheduler._task
        assert task is not None
        assert not task.done()
    assert task.cancelled()
