"""The call log, per-ticket usage and /stats against a real PostgreSQL.

Start the database with `docker compose up -d db`. Without it these tests skip locally
and fail in CI. The /stats tests insert their rows inside a transaction that is rolled
back, in a window in 2001, so they see exactly their own data and leave nothing behind.
"""

import asyncio
import importlib
import json
import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
import pytest_asyncio
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from pydantic import SecretStr

from app.agent.factory import create_ticket_agent
from app.agent.schemas import TicketClassification
from app.config import Settings
from app.db import create_pool
from app.llm.call_log import LLMCallRecord, PostgresCallLog, llm_call_logging, ticket_scope
from app.llm.chat import ChatClient
from app.llm.embeddings import MOCK_EMBEDDING_MODEL, embed_texts
from app.main import create_app
from app.migrate import run_migrations
from app.orders.provider import SeedOrdersProvider
from app.rag.ingest import ingest_policies
from app.stats.queries import collect_stats
from app.tickets import service
from app.tickets.models import NewTicket
from tests.dashboard import TEST_DASHBOARD_SECRET, dashboard_client

# Real-mode calls with a faked provider and no spend ledger: outside the daily budget.
pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("unmetered_llm")]

TICKET_SUBJECT = "Where is my order #1042?"
TICKET_BODY = "Hi, when will order #1042 arrive? My card ends in 4242. Thanks, Zoë Quist"


@pytest.fixture(scope="module")
def mock_settings(database_url: str) -> Settings:
    return Settings(
        database_url=database_url,
        llm_mock=True,
        app_env="test",
        dashboard_api_token=TEST_DASHBOARD_SECRET,
    )


@pytest.fixture(scope="module")
def prepared_database(mock_settings: Settings) -> Settings:
    run_migrations(mock_settings.database_url)

    async def ingest() -> None:
        async with await psycopg.AsyncConnection.connect(mock_settings.database_url) as conn:
            await ingest_policies(
                conn, MOCK_EMBEDDING_MODEL, lambda texts: embed_texts(texts, mock_settings)
            )

    asyncio.run(ingest())
    return mock_settings


@pytest_asyncio.fixture
async def pool(prepared_database: Settings) -> AsyncIterator[AsyncConnectionPool]:
    connection_pool = create_pool(prepared_database.database_url)
    await connection_pool.open(wait=True)
    try:
        yield connection_pool
    finally:
        await connection_pool.close()


async def rows_for(pool: AsyncConnectionPool, ids: list[UUID]) -> list[dict[str, Any]]:
    async with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("SELECT * FROM llm_calls WHERE id = ANY(%s) ORDER BY attempt", (ids,))
        return await cur.fetchall()


# --- The call log in Postgres ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_rows_are_written_and_unknown_tickets_become_null(pool: AsyncConnectionPool) -> None:
    log = PostgresCallLog(pool)
    known = await service.create_ticket(pool, new_ticket())
    records = [
        LLMCallRecord(
            purpose="classify",
            model_requested="openrouter/a",
            status="ok",
            latency_ms=120,
            ticket_id=str(known.ticket.id),
            prompt_tokens=100,
            completion_tokens=20,
            total_tokens=120,
            cost_usd=0.00012345,
            cost_source="provider",
        ),
        LLMCallRecord(
            purpose="draft",
            model_requested="openrouter/a",
            status="timeout",
            error_type="Timeout",
            latency_ms=30_000,
            ticket_id=str(uuid4()),  # no such ticket
        ),
        LLMCallRecord(
            purpose="judge",
            model_requested="openrouter/a",
            status="ok",
            latency_ms=5,
            ticket_id="eval-case-1",  # not a UUID
        ),
    ]
    for record in records:
        await log.record(record)

    rows = {row["id"]: row for row in await rows_for(pool, [r.id for r in records])}

    first, second, third = (rows[record.id] for record in records)
    assert first["ticket_id"] == known.ticket.id
    assert first["cost_usd"] == Decimal("0.00012345")
    assert (second["ticket_id"], second["status"], second["error_type"]) == (
        None,
        "timeout",
        "Timeout",
    )
    assert second["cost_usd"] is None
    assert third["ticket_id"] is None


@pytest.mark.asyncio
async def test_a_real_mode_retry_and_an_invalid_answer_land_in_postgres(
    pool: AsyncConnectionPool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real LiteLLM pipeline (with mock_response), the callback and Postgres."""
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    litellm = importlib.import_module("litellm")
    original = litellm.acompletion
    outcomes: list[str | Exception] = [
        litellm.RateLimitError(message="busy", llm_provider="openrouter", model="m"),
        "this is not json",
        '{"category": "refund", "confidence": 0.8, "order_number": null, "intent": "x"}',
    ]
    sent: list[dict[str, Any]] = []

    async def scripted(**kwargs: Any) -> Any:
        sent.append(kwargs)
        return await original(**kwargs, mock_response=outcomes.pop(0))

    async def no_wait(seconds: float) -> None:
        return None

    monkeypatch.setattr(litellm, "acompletion", scripted)
    settings = Settings(
        app_env="test",
        llm_mock=False,
        openrouter_api_key=SecretStr("sk-test"),
        llm_model="openrouter/test/main",
        llm_fallback_model=None,
    )
    created = await service.create_ticket(pool, new_ticket())
    async with llm_call_logging(PostgresCallLog(pool), settings):
        with ticket_scope(str(created.ticket.id)):
            answer = await ChatClient(settings, sleep=no_wait).complete(
                task="classify",
                messages=[{"role": "user", "content": TICKET_BODY}],
                output_model=TicketClassification,
                mock=lambda: TicketClassification.model_validate({}),
            )

    assert answer.category == "refund"
    ids = [UUID(call["metadata"]["llm_call"]["id"]) for call in sent]
    rows = await rows_for(pool, ids)
    assert [(r["attempt"], r["status"], r["error_type"]) for r in rows] == [
        (1, "error", "RateLimitError"),
        (2, "error", "InvalidStructuredOutput"),  # paid for, but unusable
        (3, "ok", None),
    ]
    assert {r["ticket_id"] for r in rows} == {created.ticket.id}
    assert rows[1]["prompt_tokens"] is not None  # the invalid answer's usage is kept
    assert not any(r["is_mock"] for r in rows)


# --- Per-ticket usage -----------------------------------------------------------------------


def test_ticket_detail_and_list_show_llm_usage_without_storing_text(
    prepared_database: Settings,
) -> None:
    async def process() -> UUID:
        pool = create_pool(prepared_database.database_url)
        await pool.open(wait=True)
        try:
            created = await service.create_ticket(pool, new_ticket())
            agent = create_ticket_agent(pool, prepared_database, SeedOrdersProvider())
            async with llm_call_logging(PostgresCallLog(pool), prepared_database):
                await service.process_ticket(pool, agent, created.ticket.id, demo_mode=False)
            return created.ticket.id
        finally:
            await pool.close()

    ticket_id = asyncio.run(process())

    with dashboard_client(create_app(prepared_database)) as client:
        detail = client.get(f"/tickets/{ticket_id}").json()
        listed = client.get("/tickets", params={"q": "order #1042", "limit": 100}).json()
        rows = asyncio.run(logged_rows(prepared_database.database_url, ticket_id))

    usage = detail["llm_usage"]
    # classify (chat), the policy search (embedding), draft_reply (chat).
    assert usage["calls"] == 3
    assert usage["models"] == ["mock/deterministic-v1", "mock/lexical-hash-v1"]
    assert (usage["is_mock"], usage["tokens_estimated"]) == (True, True)
    assert (usage["cost_usd"], usage["calls_without_cost"]) == (0.0, 0)
    assert (usage["errors"], usage["timeouts"], usage["fallback_used"]) == (0, 0, False)
    assert usage["total_tokens"] == usage["prompt_tokens"] + usage["completion_tokens"] > 0
    assert detail["llm_cost_usd"] == 0.0
    [summary] = [item for item in listed["items"] if item["id"] == str(ticket_id)]
    assert summary["llm_cost_usd"] == 0.0
    assert sorted(row["purpose"] for row in rows) == ["classify", "draft", "embed"]
    stored = json.dumps(rows, default=str)
    for text in ("1042 arrive", "4242", "Zoë", "Quist", detail["draft_reply"][:40]):
        assert text not in stored


async def logged_rows(database_url: str, ticket_id: UUID) -> list[dict[str, Any]]:
    async with (
        await psycopg.AsyncConnection.connect(database_url) as conn,
        conn.cursor(row_factory=dict_row) as cur,
    ):
        await cur.execute("SELECT * FROM llm_calls WHERE ticket_id = %s", (ticket_id,))
        return await cur.fetchall()


# --- /stats -----------------------------------------------------------------------------------

NOW = datetime(2001, 1, 7, 12, 0, tzinfo=UTC)


def at(day: int, hour: int = 10) -> datetime:
    return datetime(2001, 1, day, hour, 0, tzinfo=UTC)


async def insert_ticket(
    conn: psycopg.AsyncConnection[Any],
    received_at: datetime,
    status: str,
    category: str | None,
    action: str | None = None,
    decided_after_s: int | None = None,
) -> UUID:
    cursor = await conn.execute(
        """
        INSERT INTO tickets (message_id, customer_email, subject, body, source, received_at,
                             created_at, status, category, decision_action, decided_at,
                             final_reply, error)
        VALUES (%(message_id)s, 'stats@example.com', 'Stats', 'Body', 'eval', %(received_at)s,
                %(received_at)s, %(status)s, %(category)s, %(action)s, %(decided_at)s,
                %(final_reply)s, %(error)s)
        RETURNING id
        """,
        {
            "message_id": f"<stats-{uuid4()}@tests.example>",
            "received_at": received_at,
            "status": status,
            "category": category,
            "action": action,
            "decided_at": None
            if decided_after_s is None
            else received_at + timedelta(seconds=decided_after_s),
            "final_reply": "Reply" if status in ("approved", "auto_approved") else None,
            "error": "boom" if status == "failed" else None,
        },
    )
    row = await cursor.fetchone()
    assert row is not None
    return UUID(str(row[0]))


async def insert_call(
    conn: psycopg.AsyncConnection[Any], created_at: datetime, **values: Any
) -> None:
    row: dict[str, Any] = {
        "ticket_id": None,
        "purpose": "classify",
        "model_requested": "openrouter/a",
        "provider": "openrouter",
        "prompt_tokens": None,
        "completion_tokens": None,
        "total_tokens": None,
        "cost_usd": None,
        "cost_source": None,
        "latency_ms": 0,
        "status": "ok",
        "error_type": None,
        "attempt": 1,
        "fallback_used": False,
        "is_mock": False,
        "created_at": created_at,
    } | values
    columns = ", ".join(row)
    placeholders = ", ".join(f"%({name})s" for name in row)
    await conn.execute(f"INSERT INTO llm_calls ({columns}) VALUES ({placeholders})", row)  # noqa: S608


@pytest_asyncio.fixture
async def rollback_conn(
    prepared_database: Settings,
) -> AsyncIterator[psycopg.AsyncConnection[Any]]:
    url = prepared_database.database_url
    async with (
        await psycopg.AsyncConnection.connect(url) as conn,
        conn.transaction(force_rollback=True),
    ):
        yield conn


@pytest.mark.asyncio
async def test_stats_of_an_empty_window(rollback_conn: psycopg.AsyncConnection[Any]) -> None:
    stats = await collect_stats(rollback_conn, days=7, now=NOW)

    assert stats.window.since == datetime(2001, 1, 1, tzinfo=UTC)
    assert stats.tickets.total == 0
    assert stats.tickets.by_status == {}
    assert stats.approvals.approval_rate is None
    assert stats.approvals.turnaround_p50_s is None
    assert stats.llm.calls == 0
    assert stats.llm.error_rate is None
    assert stats.llm.latency_p95_ms is None
    assert stats.llm.cost_usd == 0
    assert stats.llm.cost_per_ticket_usd is None
    assert stats.llm.by_model == []
    assert [point.day.day for point in stats.daily] == [1, 2, 3, 4, 5, 6, 7]
    assert all(point.tickets == point.llm_calls == 0 for point in stats.daily)
    assert all(point.approval_rate is None for point in stats.daily)


@pytest.mark.asyncio
async def test_stats_against_seeded_rows(rollback_conn: psycopg.AsyncConnection[Any]) -> None:
    conn = rollback_conn
    t1 = await insert_ticket(conn, at(2), "auto_approved", "order_status", "auto", 1)
    t2 = await insert_ticket(conn, at(3), "approved", "refund", "approve", 600)
    await insert_ticket(conn, at(3, 11), "approved", "return", "edit", 1200)
    await insert_ticket(conn, at(5), "rejected", "complaint", "reject", 3000)
    await insert_ticket(conn, at(6), "awaiting_approval", "refund")
    await insert_ticket(conn, at(7, 8), "failed", None)
    await insert_ticket(  # before the window: never counted
        conn, datetime(2000, 12, 31, 23, 59, tzinfo=UTC), "approved", "refund", "approve", 60
    )
    # Ticket 1: classify, a draft that timed out, the draft again on the fallback model.
    await insert_call(
        conn,
        at(2),
        ticket_id=t1,
        latency_ms=100,
        prompt_tokens=100,
        completion_tokens=20,
        total_tokens=120,
        cost_usd=0.001,
        cost_source="provider",
    )
    await insert_call(
        conn, at(2), ticket_id=t1, purpose="draft", latency_ms=400, status="timeout",
        error_type="Timeout",
    )  # fmt: skip
    await insert_call(
        conn,
        at(2),
        ticket_id=t1,
        purpose="draft",
        model_requested="openrouter/b",
        latency_ms=200,
        prompt_tokens=200,
        completion_tokens=50,
        total_tokens=250,
        cost_usd=0.002,
        cost_source="provider",
        attempt=2,
        fallback_used=True,
    )
    await insert_call(
        conn, at(3), ticket_id=t2, latency_ms=50, status="error", error_type="RateLimitError"
    )
    # Answered, but nobody knows the price: the one call "without cost".
    await insert_call(
        conn,
        at(3),
        ticket_id=t2,
        latency_ms=300,
        prompt_tokens=50,
        completion_tokens=10,
        total_tokens=60,
    )
    await insert_call(
        conn,
        at(3),
        purpose="embed",
        model_requested="mock/lexical-hash-v1",
        provider="mock",
        is_mock=True,
        prompt_tokens=10,
        completion_tokens=0,
        total_tokens=10,
        cost_usd=0,
        cost_source="mock",
    )
    await insert_call(conn, datetime(2000, 12, 30, tzinfo=UTC), cost_usd=9, cost_source="mock")

    stats = await collect_stats(conn, days=7, now=NOW)

    assert stats.tickets.total == 6
    assert stats.tickets.by_status == {
        "auto_approved": 1,
        "approved": 2,
        "rejected": 1,
        "awaiting_approval": 1,
        "failed": 1,
    }
    assert stats.tickets.by_category == {
        "order_status": 1,
        "refund": 2,
        "return": 1,
        "complaint": 1,
        "unclassified": 1,
    }
    approvals = stats.approvals
    assert (approvals.auto_approved, approvals.approved, approvals.edited) == (1, 1, 1)
    assert (approvals.rejected, approvals.pending) == (1, 1)
    assert approvals.approval_rate == pytest.approx(3 / 4)
    assert approvals.auto_approval_rate == pytest.approx(1 / 5)
    assert approvals.edit_rate == pytest.approx(1 / 3)
    assert approvals.rejection_rate == pytest.approx(1 / 3)
    # Human decisions after 600, 1200 and 3000 s: median 1200, p95 interpolated.
    assert approvals.turnaround_p50_s == pytest.approx(1200)
    assert approvals.turnaround_p95_s == pytest.approx(1200 + 0.9 * 1800)

    llm = stats.llm
    # Real calls only; the mock embedding is counted apart and skews nothing.
    assert (llm.calls, llm.mock_calls, llm.mock_estimated_tokens) == (5, 1, 10)
    assert (llm.error_rate, llm.timeout_rate, llm.fallback_rate) == (0.2, 0.2, 0.2)
    # Latencies 50, 100, 200, 300, 400 ms.
    assert llm.latency_p50_ms == pytest.approx(200)
    assert llm.latency_p95_ms == pytest.approx(300 + 0.8 * 100)
    assert (llm.prompt_tokens, llm.completion_tokens, llm.total_tokens) == (350, 80, 430)
    assert llm.cost_usd == pytest.approx(0.003)
    # The timeout and the rate limit have no tokens, so no price is missing for them.
    assert llm.calls_without_cost == 1
    assert llm.tickets_with_calls == 2
    assert llm.cost_per_ticket_usd == pytest.approx(0.0015)
    by_model = {(m.model, m.is_mock): m for m in llm.by_model}
    model_a = by_model[("openrouter/a", False)]
    assert (model_a.calls, model_a.errors, model_a.timeouts, model_a.fallbacks) == (4, 1, 1, 0)
    assert model_a.cost_usd == pytest.approx(0.001)
    assert model_a.calls_without_cost == 1
    model_b = by_model[("openrouter/b", False)]
    assert (model_b.calls, model_b.fallbacks, model_b.latency_p50_ms) == (1, 1, 200)
    assert by_model[("mock/lexical-hash-v1", True)].provider == "mock"

    daily = {point.day.day: point for point in stats.daily}
    assert [daily[d].tickets for d in range(1, 8)] == [0, 1, 2, 0, 1, 1, 1]
    assert [daily[d].llm_calls for d in range(1, 8)] == [0, 3, 2, 0, 0, 0, 0]
    assert [daily[d].mock_calls for d in range(1, 8)] == [0, 0, 1, 0, 0, 0, 0]
    assert daily[2].cost_usd == pytest.approx(0.003)
    assert [daily[d].approval_rate for d in (1, 2, 3, 5, 6, 7)] == [None, 1.0, 1.0, 0.0, None, None]


def test_stats_endpoint(prepared_database: Settings) -> None:
    with dashboard_client(create_app(prepared_database)) as client:
        response = client.get("/stats", params={"days": 3})
        default = client.get("/stats")

    assert response.status_code == 200
    body = response.json()
    assert body["window"]["days"] == 3
    assert len(body["daily"]) == 3
    assert set(body) == {"window", "tickets", "approvals", "llm", "daily"}
    assert default.json()["window"]["days"] == 7


def new_ticket() -> NewTicket:
    return NewTicket(
        message_id=f"<obs-{uuid4()}@tests.example>",
        customer_email="emma.janssens@example.com",
        customer_name="Zoë Quist",
        subject=TICKET_SUBJECT,
        body=TICKET_BODY,
        source="eval",
        received_at=datetime.now(UTC),
    )
