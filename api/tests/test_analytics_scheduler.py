"""The nightly report loop, driven by a fake clock (no database, no real waiting)."""

import asyncio
import logging
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.analytics.scheduler import WeeklyReportScheduler, next_run_at
from app.config import Settings
from app.main import create_app

UNREACHABLE_DB = "postgresql://nobody:nothing@127.0.0.1:1/none"


class FakeClock:
    def __init__(self, now: datetime) -> None:
        self.now = now
        self.sleeps: list[float] = []

    def __call__(self) -> datetime:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += timedelta(seconds=seconds)


class StopLoopError(Exception):
    """Raised by a test job to end `run_forever` after a few nights."""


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
async def test_the_loop_runs_the_job_once_a_night_at_the_report_hour() -> None:
    clock = FakeClock(datetime(2026, 12, 12, 15, 0, tzinfo=UTC))
    runs: list[datetime] = []

    async def job(now: datetime) -> list[date]:
        runs.append(now)
        if len(runs) == 3:
            raise asyncio.CancelledError  # stands in for shutdown
        return [now.date()]

    scheduler = WeeklyReportScheduler(job, hour_utc=2, clock=clock, sleep=clock.sleep)
    with pytest.raises(asyncio.CancelledError):
        await scheduler.run_forever()

    assert runs == [
        datetime(2026, 12, 13, 2, tzinfo=UTC),
        datetime(2026, 12, 14, 2, tzinfo=UTC),
        datetime(2026, 12, 15, 2, tzinfo=UTC),
    ]
    assert clock.sleeps == [11 * 3600, 24 * 3600, 24 * 3600]


@pytest.mark.asyncio
async def test_a_failing_job_is_logged_by_class_only_and_the_loop_goes_on(
    caplog: pytest.LogCaptureFixture,
) -> None:
    clock = FakeClock(datetime(2026, 12, 12, 15, 0, tzinfo=UTC))
    runs = 0

    async def job(now: datetime) -> list[date]:
        nonlocal runs
        runs += 1
        if runs == 1:
            raise RuntimeError("password=hunter2 at db.internal")
        raise asyncio.CancelledError

    scheduler = WeeklyReportScheduler(job, hour_utc=2, clock=clock, sleep=clock.sleep)
    with caplog.at_level(logging.WARNING), pytest.raises(asyncio.CancelledError):
        await scheduler.run_forever()

    assert runs == 2  # the second night still ran
    assert "Weekly report job failed: RuntimeError" in caplog.text
    assert "hunter2" not in caplog.text


@pytest.mark.asyncio
async def test_close_cancels_a_sleeping_scheduler() -> None:
    async def job(now: datetime) -> list[date]:
        raise AssertionError("must not run")

    scheduler = WeeklyReportScheduler(job, hour_utc=2)  # real clock: sleeps for hours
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

    clock = FakeClock(datetime(2026, 12, 12, 1, 59, tzinfo=UTC))
    scheduler = WeeklyReportScheduler(job, hour_utc=2, clock=clock, sleep=clock.sleep)
    scheduler.start()
    await asyncio.wait_for(started.wait(), timeout=2)

    await asyncio.wait_for(scheduler.close(), timeout=2)

    assert cancelled.is_set()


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


@pytest.mark.asyncio
async def test_a_timer_that_fires_early_sleeps_again_instead_of_running_early() -> None:
    clock = FakeClock(datetime(2026, 12, 12, 1, 0, tzinfo=UTC))
    runs: list[datetime] = []

    async def early_sleep(seconds: float) -> None:
        clock.sleeps.append(seconds)
        clock.now += timedelta(seconds=seconds - 0.5 if seconds > 1 else seconds)

    async def job(now: datetime) -> list[date]:
        runs.append(now)
        raise asyncio.CancelledError

    scheduler = WeeklyReportScheduler(job, hour_utc=2, clock=clock, sleep=early_sleep)
    with pytest.raises(asyncio.CancelledError):
        await scheduler.run_forever()

    assert runs == [datetime(2026, 12, 12, 2, tzinfo=UTC)]
    assert clock.sleeps == [3600, 0.5]
