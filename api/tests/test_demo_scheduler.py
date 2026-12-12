"""The daily demo reset loop and command, without a database: a fake clock drives the loop,
and the API's wiring is checked with an unreachable database."""

import argparse
import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import main
from app.analytics.scheduler import WeeklyReportScheduler
from app.config import Settings
from app.demo.reset import ResetNotAllowed, ResetResult, refusal, reset_demo, seed_allowed
from app.demo.scheduler import DemoResetScheduler
from app.intake.runner import IntakeRunner
from app.llm import call_log, daily_budget
from app.main import create_app, start_demo_reset_scheduler

UNREACHABLE_DB = "postgresql://nobody:nothing@127.0.0.1:1/none"
START = datetime(2026, 12, 12, 15, 0, tzinfo=UTC)
DONE = ResetResult(ran=True, deleted_tickets=12, seeded_tickets=10)


class FakeClock:
    def __init__(self, now: datetime) -> None:
        self.now = now
        self.sleeps: list[float] = []

    def __call__(self) -> datetime:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += timedelta(seconds=seconds)


def scheduler_with(clock: FakeClock, job: Any, **options: Any) -> DemoResetScheduler:
    return DemoResetScheduler(job, hour_utc=3, clock=clock, sleep=clock.sleep, **options)


@pytest.mark.asyncio
async def test_the_reset_runs_at_the_reset_hour_every_day_and_never_at_start_up() -> None:
    clock = FakeClock(START)
    runs: list[datetime] = []

    async def job() -> ResetResult:
        runs.append(clock.now)
        if len(runs) == 3:
            raise asyncio.CancelledError  # stands in for shutdown
        return DONE

    with pytest.raises(asyncio.CancelledError):
        await scheduler_with(clock, job).run_forever()

    assert runs == [
        datetime(2026, 12, 13, 3, tzinfo=UTC),
        datetime(2026, 12, 14, 3, tzinfo=UTC),
        datetime(2026, 12, 15, 3, tzinfo=UTC),
    ]


@pytest.mark.asyncio
async def test_a_failed_reset_is_logged_and_the_loop_goes_on(
    caplog: pytest.LogCaptureFixture,
) -> None:
    clock = FakeClock(START)
    runs = 0

    async def job() -> ResetResult:
        nonlocal runs
        runs += 1
        if runs == 1:
            raise psycopg.errors.LockNotAvailable("row lock held by user hunter2")
        raise asyncio.CancelledError

    with caplog.at_level(logging.WARNING), pytest.raises(asyncio.CancelledError):
        await scheduler_with(clock, job).run_forever()

    assert runs == 2
    assert "Demo reset failed on the database: LockNotAvailable (SQLSTATE 55P03)" in caplog.text
    assert "hunter2" not in caplog.text


@pytest.mark.asyncio
async def test_a_reset_that_runs_too_long_is_stopped(caplog: pytest.LogCaptureFixture) -> None:
    async def job() -> ResetResult:
        await asyncio.sleep(10)
        return DONE

    scheduler = DemoResetScheduler(job, hour_utc=3, job_timeout_s=0.05)
    with caplog.at_level(logging.WARNING):
        assert await scheduler.run_once() is None

    assert "Demo reset timed out" in caplog.text


@pytest.mark.asyncio
async def test_a_reset_without_seed_warns_that_the_demo_is_empty(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def job() -> ResetResult:
        return ResetResult(ran=True, deleted_tickets=4, seeded_tickets=None)

    with caplog.at_level(logging.WARNING):
        await DemoResetScheduler(job, hour_utc=3).run_once()

    assert "did not re-seed" in caplog.text


def test_the_api_starts_the_reset_only_in_demo_mode_and_stops_it_on_shutdown() -> None:
    normal = create_app(Settings(database_url=UNREACHABLE_DB, demo_mode=False))
    with TestClient(normal):
        assert normal.state.demo_reset_scheduler is None

    demo = create_app(Settings(database_url=UNREACHABLE_DB, demo_mode=True))
    with TestClient(demo):
        scheduler = demo.state.demo_reset_scheduler
        assert isinstance(scheduler, DemoResetScheduler)
        task = scheduler._task
        assert task is not None
        assert not task.done()
    assert task.cancelled()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("changes", "seeds"),
    [
        ({"llm_mock": True}, True),
        ({"llm_mock": False}, False),
        ({"llm_mock": False, "demo_reset_allow_real_llm": True}, True),
    ],
)
async def test_the_scheduled_reset_seeds_with_a_real_model_only_when_allowed(
    monkeypatch: pytest.MonkeyPatch, changes: dict[str, Any], seeds: bool
) -> None:
    calls: list[bool] = []

    async def fake_reset(
        settings: Settings, pool: Any, agent: Any, *, seed: bool, force: bool
    ) -> ResetResult:
        assert not force  # the scheduled reset never forces
        calls.append(seed)
        return DONE

    monkeypatch.setattr(main, "reset_demo", fake_reset)
    settings = Settings(database_url=UNREACHABLE_DB, demo_mode=True, **changes)
    scheduler = start_demo_reset_scheduler(settings, pool=None, agent=None)  # type: ignore[arg-type]
    assert scheduler is not None
    try:
        await scheduler.job()
    finally:
        await scheduler.close()

    assert calls == [seeds]


def test_no_reset_scheduler_without_demo_mode() -> None:
    settings = Settings(database_url=UNREACHABLE_DB, demo_mode=False)
    assert start_demo_reset_scheduler(settings, pool=None, agent=None) is None  # type: ignore[arg-type]


def test_on_shutdown_the_schedulers_and_runner_stop_while_the_budget_is_still_installed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nothing that can call an LLM may outlive the call log and the daily budget."""
    seen: list[tuple[str, bool, bool]] = []

    def recording(name: str, close: Any) -> Any:
        async def wrapper(self: Any, *args: Any, **kwargs: Any) -> None:
            seen.append((name, daily_budget._ledger is not None, call_log.logging_enabled()))
            await close(self, *args, **kwargs)

        return wrapper

    monkeypatch.setattr(DemoResetScheduler, "close", recording("demo", DemoResetScheduler.close))
    monkeypatch.setattr(
        WeeklyReportScheduler, "close", recording("reports", WeeklyReportScheduler.close)
    )
    monkeypatch.setattr(IntakeRunner, "close", recording("runner", IntakeRunner.close))
    app = create_app(Settings(database_url=UNREACHABLE_DB, demo_mode=True, reports_enabled=True))
    with TestClient(app):
        pass

    assert seen == [("reports", True, True), ("demo", True, True), ("runner", True, True)]
    assert daily_budget._ledger is None  # and the budget is gone afterwards


@pytest.mark.asyncio
async def test_the_reset_refuses_without_demo_mode_unless_forced() -> None:
    settings = Settings(database_url=UNREACHABLE_DB, demo_mode=False)

    with pytest.raises(ResetNotAllowed):
        await reset_demo(settings, None, None, seed=True, force=False)  # type: ignore[arg-type]


# --- The command --------------------------------------------------------------------------


def args(force: bool = False, allow_real_llm: bool = False) -> argparse.Namespace:
    return argparse.Namespace(force=force, allow_real_llm=allow_real_llm, extra=0)


def test_the_command_refuses_without_demo_mode_unless_forced() -> None:
    normal = Settings(demo_mode=False, llm_mock=True)

    reason = refusal(normal, args())

    assert reason is not None
    assert "DEMO_MODE is not true" in reason
    assert refusal(normal, args(force=True)) is None
    assert refusal(Settings(demo_mode=True, llm_mock=True), args()) is None


def test_the_command_refuses_a_real_model_unless_allowed() -> None:
    real = Settings(demo_mode=True, llm_mock=False)

    reason = refusal(real, args())

    assert reason is not None
    assert "--allow-real-llm" in reason
    assert refusal(real, args(allow_real_llm=True)) is None
    assert seed_allowed(Settings(llm_mock=True), allow_real_llm=False)
