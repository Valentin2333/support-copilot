"""Weekly reports against a real PostgreSQL, in a scratch database.

Start the database with `docker compose up -d db`. Without it these tests skip locally
and fail in CI. The scratch database means the report sees exactly the rows these tests
insert, and nothing is left behind.
"""

import asyncio
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from psycopg_pool import AsyncConnectionPool

from app.analytics import weekly_report
from app.analytics.extract import TICKETS_SQL
from app.analytics.scheduler import REPORT_LOCK_ID, run_nightly_reports
from app.analytics.service import generate_weekly_report
from app.analytics.store import get_report, list_reports
from app.analytics.transform import TICKET_COLUMNS
from app.analytics.weeks import WeekWindow
from app.config import Settings
from app.db import create_pool
from app.main import create_app
from tests.conftest import scratch_database

pytestmark = pytest.mark.integration

WEEK = WeekWindow(date(2026, 11, 30))
MONDAY = datetime(2026, 11, 30, tzinfo=UTC)
CUSTOMER_EMAIL = "zoe.quist@example.com"
CUSTOMER_TEXT = "Zoë Quist, card ending 4242"


@pytest.fixture(scope="module")
def settings(database_url: str) -> Iterator[Settings]:
    with scratch_database(database_url) as url:
        yield Settings(database_url=url, llm_mock=True, app_env="test", reports_enabled=False)


@pytest_asyncio.fixture
async def pool(settings: Settings) -> AsyncIterator[AsyncConnectionPool]:
    connection_pool = create_pool(settings.database_url)
    await connection_pool.open(wait=True)
    try:
        async with connection_pool.connection() as conn:
            await conn.execute("TRUNCATE weekly_reports, llm_calls, tickets")
        yield connection_pool
    finally:
        await connection_pool.close()


async def add_ticket(pool: AsyncConnectionPool, received_at: datetime, **values: Any) -> UUID:
    row = {
        "message_id": f"<{uuid4()}@test>",
        "source": "test_form",
        "status": "awaiting_approval",
        "category": "refund",
        "approval_reasons": '["refund_request"]',
        "decision_action": None,
        "decided_at": None,
        "final_reply": None,
        "error": None,
    } | values
    async with pool.connection() as conn:
        cursor = await conn.execute(
            """
            INSERT INTO tickets (message_id, customer_email, customer_name, subject, body,
                                 source, received_at, created_at, status, category,
                                 approval_reasons, decision_action, decided_at, final_reply,
                                 error)
            VALUES (%(message_id)s, %(email)s, %(name)s, %(text)s, %(text)s, %(source)s,
                    %(received_at)s, %(received_at)s, %(status)s, %(category)s,
                    %(approval_reasons)s::jsonb, %(decision_action)s, %(decided_at)s,
                    %(final_reply)s, %(error)s)
            RETURNING id
            """,
            row
            | {
                "email": CUSTOMER_EMAIL,
                "name": "Zoë Quist",
                "text": CUSTOMER_TEXT,
                "received_at": received_at,
            },
        )
        result = await cursor.fetchone()
    assert result is not None
    ticket_id: UUID = result[0]
    return ticket_id


async def add_call(
    pool: AsyncConnectionPool, ticket_id: UUID | None, created_at: datetime, **values: Any
) -> None:
    row = {
        "model": "openrouter/anthropic/claude-haiku-5.5",
        "cost": Decimal("0.00012"),
        "cost_source": "provider",
        "is_mock": False,
        "latency_ms": 900,
    } | values
    async with pool.connection() as conn:
        await conn.execute(
            """
            INSERT INTO llm_calls (ticket_id, purpose, model_requested, provider, prompt_tokens,
                                   completion_tokens, total_tokens, cost_usd, cost_source,
                                   latency_ms, status, is_mock, created_at)
            VALUES (%(ticket_id)s, 'classify', %(model)s, 'openrouter', 600, 60, 660, %(cost)s,
                    %(cost_source)s, %(latency_ms)s, 'ok', %(is_mock)s, %(created_at)s)
            """,
            row | {"ticket_id": ticket_id, "created_at": created_at},
        )


async def seed_week(pool: AsyncConnectionPool) -> None:
    previous = await add_ticket(pool, MONDAY - timedelta(days=2))
    await add_call(pool, previous, MONDAY - timedelta(days=2))
    first = await add_ticket(pool, MONDAY + timedelta(hours=9))
    second = await add_ticket(
        pool,
        MONDAY + timedelta(days=1),
        category="order_status",
        status="auto_approved",
        approval_reasons="[]",
        decision_action="auto",
        decided_at=MONDAY + timedelta(days=1),
        final_reply="Your parcel is on its way.",
    )
    await add_ticket(
        pool, MONDAY + timedelta(days=2), status="failed", error="classification failed"
    )
    await add_call(pool, first, MONDAY + timedelta(hours=9))
    await add_call(pool, second, MONDAY + timedelta(days=1), cost=None, cost_source=None)
    await add_call(
        pool,
        second,
        MONDAY + timedelta(days=1),
        model="mock/deterministic-v1",
        cost=Decimal(0),
        cost_source="mock",
        is_mock=True,
        latency_ms=0,
    )
    await add_ticket(pool, MONDAY + timedelta(days=7))  # the next week


def test_the_extract_query_selects_exactly_the_report_columns() -> None:
    selected = TICKETS_SQL.split("SELECT", 1)[1].split("FROM", 1)[0]
    assert [column.strip() for column in selected.split(",")] == list(TICKET_COLUMNS)


@pytest.mark.asyncio
async def test_generating_a_week_twice_keeps_one_row_with_the_latest_numbers(
    pool: AsyncConnectionPool,
) -> None:
    await seed_week(pool)
    first_run = datetime(2026, 12, 5, 2, tzinfo=UTC)
    second_run = datetime(2026, 12, 7, 2, tzinfo=UTC)

    async with pool.connection() as conn:
        partial, _ = await generate_weekly_report(conn, WEEK, first_run)
    await add_ticket(pool, MONDAY + timedelta(days=5))
    async with pool.connection() as conn:
        final, markdown = await generate_weekly_report(conn, WEEK, second_run)
        stored = await get_report(conn, WEEK.start)
        listed = await list_reports(conn, 10)

    assert partial.volume.tickets == 3
    assert not partial.week.is_complete
    assert [summary.week_start for summary in listed] == [WEEK.start]
    assert stored is not None
    assert stored.generated_at == second_run
    assert stored.is_complete
    assert stored.metrics == final
    assert stored.markdown == markdown

    m = final
    assert m.volume.tickets == 4
    assert m.volume.previous_week_tickets == 1
    assert m.top_issues.categories[0].key == "refund"
    assert m.approvals.auto_approved == 1
    assert m.failures.failed == 1
    assert m.llm.calls == 2
    assert m.llm.cost_usd == pytest.approx(0.00012)
    assert m.llm.calls_without_cost == 1
    assert m.llm.cost_per_ticket_is_lower_bound
    assert m.mock_llm.calls == 1
    for secret in (CUSTOMER_EMAIL, "Zoë", "4242", "classification failed"):
        assert secret not in stored.markdown
        assert secret not in stored.metrics.model_dump_json()


@pytest.mark.asyncio
async def test_the_nightly_job_finalises_last_week_once_and_then_only_the_current_week(
    pool: AsyncConnectionPool,
) -> None:
    monday_night = datetime(2026, 12, 7, 2, tzinfo=UTC)

    assert await run_nightly_reports(pool, monday_night) == [date(2026, 11, 30), date(2026, 12, 7)]
    assert await run_nightly_reports(pool, monday_night + timedelta(days=1)) == [date(2026, 12, 7)]


@pytest.mark.asyncio
async def test_the_nightly_job_skips_while_another_instance_holds_the_lock(
    pool: AsyncConnectionPool, settings: Settings
) -> None:
    async with await psycopg.AsyncConnection.connect(
        settings.database_url, autocommit=True
    ) as other:
        await other.execute("SELECT pg_advisory_lock(%s)", (REPORT_LOCK_ID,))
        skipped = await run_nightly_reports(pool, datetime(2026, 12, 7, 2, tzinfo=UTC))
        await other.execute("SELECT pg_advisory_unlock(%s)", (REPORT_LOCK_ID,))

    assert skipped == []
    async with pool.connection() as conn:
        assert await list_reports(conn, 10) == []


@pytest.mark.asyncio
async def test_the_endpoints_list_and_serve_reports(
    pool: AsyncConnectionPool, settings: Settings
) -> None:
    await seed_week(pool)
    async with pool.connection() as conn:
        await generate_weekly_report(conn, WEEK, datetime(2026, 12, 7, 2, tzinfo=UTC))

    def calls() -> list[Any]:
        with TestClient(create_app(settings)) as client:
            return [
                client.get("/reports/weekly"),
                client.get("/reports/weekly/2026-11-30"),
                client.get("/reports/weekly/2026-11-23"),
                client.get("/reports/weekly/2026-12-01"),
            ]

    listed, detail, missing, not_monday = await asyncio.to_thread(calls)

    assert listed.status_code == 200
    assert listed.json() == [
        {"week_start": "2026-11-30", "generated_at": "2026-12-07T02:00:00Z", "is_complete": True}
    ]
    assert detail.status_code == 200
    body = detail.json()
    assert body["metrics"]["volume"]["tickets"] == 3
    assert body["markdown"].startswith("# Weekly report: 2026-11-30 to 2026-12-06 (UTC)")
    assert missing.status_code == 404
    assert not_monday.status_code == 422


@pytest.mark.asyncio
async def test_the_cli_stores_a_week_and_writes_the_markdown(
    pool: AsyncConnectionPool,
    settings: Settings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    await seed_week(pool)
    monkeypatch.setattr(weekly_report, "get_settings", lambda: settings)
    out = tmp_path / "report.md"

    # Any day of the week selects its Monday.
    code = await asyncio.to_thread(weekly_report.main, ["--week", "2026-12-03", "--out", str(out)])

    assert code == 0
    printed = capsys.readouterr().out
    assert "week of 2026-11-30" in printed
    assert str(out) in printed
    assert out.read_text(encoding="utf-8").startswith("# Weekly report: 2026-11-30")
    async with pool.connection() as conn:
        assert [r.week_start for r in await list_reports(conn, 10)] == [date(2026, 11, 30)]


def test_the_cli_defaults_to_the_last_complete_week() -> None:
    now = datetime(2026, 12, 12, 15, tzinfo=UTC)  # a Saturday
    assert weekly_report.chosen_week(None, now).start == date(2026, 11, 30)
    assert weekly_report.chosen_week(date(2026, 12, 13), now).start == date(2026, 12, 7)
