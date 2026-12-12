"""Milestone 8 against a real PostgreSQL: the test form's spend caps, the ticket counts,
reprocessing, the dashboard config and the extra demo tickets.

A scratch database of its own (created and dropped here), because the caps and counts
look at every ticket in the table. Start the server with `docker compose up -d db`;
without it these tests skip locally and fail in CI.
"""

import asyncio
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
import pytest_asyncio
from fastapi import FastAPI
from psycopg_pool import AsyncConnectionPool

from app.config import Settings
from app.db import create_pool
from app.intake.runner import IntakeRunner
from app.llm.embeddings import MOCK_EMBEDDING_MODEL, embed_texts
from app.main import create_app
from app.orders.provider import SeedOrdersProvider
from app.rag.ingest import ingest_policies
from app.tickets import service
from app.tickets.models import NewTicket, TicketSource
from app.tickets.seed_demo import DEMO_TICKETS, extra_demo_tickets, seed_demo_tickets
from app.tickets.service import FormSpendCapReached, FormSpendCaps, FormTurnedOff
from tests.conftest import scratch_database
from tests.dashboard import ACTOR_HEADERS, TEST_ACTOR, TEST_DASHBOARD_SECRET, dashboard_client
from tests.signed import TEST_FORM_SECRET, TEST_OUTBOX_SECRET, TEST_WEBHOOK_SECRET, signed_post

pytestmark = pytest.mark.integration

HOUR = 3600
DAY = 24 * HOUR


@pytest.fixture(scope="module")
def database(database_url: str) -> Iterator[str]:
    with scratch_database(database_url) as url:
        yield url


@pytest.fixture
def empty_database(database: str) -> str:
    """The scratch database without tickets: each test counts from zero. Test-form runs
    outlive their ticket (migration 0008), so they are deleted too."""
    with psycopg.connect(database) as conn:
        conn.execute("DELETE FROM tickets")
        conn.execute("DELETE FROM test_form_runs")
    return database


@pytest_asyncio.fixture
async def pool(empty_database: str) -> AsyncIterator[AsyncConnectionPool]:
    connection_pool = create_pool(empty_database)
    await connection_pool.open(wait=True)
    try:
        yield connection_pool
    finally:
        await connection_pool.close()


def new_ticket(source: TicketSource = "test_form", message_id: str | None = None) -> NewTicket:
    return NewTicket(
        message_id=message_id or f"form-{uuid4()}@dashboard.example",
        customer_email="visitor@example.com",
        subject="Where is my order #1042?",
        body="Hi, when will order #1042 arrive?",
        source=source,
        # Far in the past on purpose: the caps count arrival at the API, not this.
        received_at=datetime(2020, 1, 1, tzinfo=UTC),
    )


async def age(pool: AsyncConnectionPool, ticket_id: UUID, minutes: int) -> None:
    """Pretend the ticket's agent runs started `minutes` ago."""
    async with pool.connection() as conn:
        await conn.execute(
            "UPDATE test_form_runs SET started_at = now() - make_interval(mins => %s) "
            "WHERE ticket_id = %s",
            (minutes, ticket_id),
        )


async def count_tickets(pool: AsyncConnectionPool) -> int:
    async with pool.connection() as conn:
        cursor = await conn.execute("SELECT count(*) FROM tickets")
        row = await cursor.fetchone()
    assert row is not None
    return int(row[0])


# --- Spend caps, in the service --------------------------------------------------------


@pytest.mark.asyncio
async def test_the_hourly_cap_allows_exactly_its_number(pool: AsyncConnectionPool) -> None:
    caps = FormSpendCaps(per_hour=2, per_day=100)

    first = await service.create_capped_ticket(pool, new_ticket(), caps)
    second = await service.create_capped_ticket(pool, new_ticket(), caps)
    with pytest.raises(FormSpendCapReached) as refused:
        await service.create_capped_ticket(pool, new_ticket(), caps)

    assert (first.created, second.created) == (True, True)
    assert 3590 <= refused.value.retry_after_s <= HOUR  # the first leaves the window in ~1 h
    assert await count_tickets(pool) == 2  # nothing was created by the refused call


@pytest.mark.asyncio
async def test_a_slot_frees_up_when_the_oldest_ticket_leaves_the_hour(
    pool: AsyncConnectionPool,
) -> None:
    caps = FormSpendCaps(per_hour=2, per_day=100)
    oldest = await service.create_capped_ticket(pool, new_ticket(), caps)
    await service.create_capped_ticket(pool, new_ticket(), caps)
    await age(pool, oldest.ticket.id, minutes=59)

    with pytest.raises(FormSpendCapReached) as refused:
        await service.create_capped_ticket(pool, new_ticket(), caps)
    assert 1 <= refused.value.retry_after_s <= 60

    await age(pool, oldest.ticket.id, minutes=61)
    third = await service.create_capped_ticket(pool, new_ticket(), caps)
    assert third.created


@pytest.mark.asyncio
async def test_the_daily_cap_counts_the_last_24_hours(pool: AsyncConnectionPool) -> None:
    caps = FormSpendCaps(per_hour=100, per_day=3)
    for minutes in (23 * 60, 5 * 60, 0):
        created = await service.create_capped_ticket(pool, new_ticket(), caps)
        await age(pool, created.ticket.id, minutes)

    with pytest.raises(FormSpendCapReached) as refused:
        await service.create_capped_ticket(pool, new_ticket(), caps)
    # The oldest (23 h ago) leaves the 24-hour window in about an hour.
    assert 3590 <= refused.value.retry_after_s <= HOUR

    async with pool.connection() as conn:
        await conn.execute("UPDATE test_form_runs SET started_at = started_at - interval '2 hours'")
    assert (await service.create_capped_ticket(pool, new_ticket(), caps)).created


@pytest.mark.asyncio
async def test_retry_after_is_the_longer_wait_when_both_caps_are_reached(
    pool: AsyncConnectionPool,
) -> None:
    caps = FormSpendCaps(per_hour=1, per_day=2)
    early = await service.create_capped_ticket(pool, new_ticket(), caps)
    await age(pool, early.ticket.id, minutes=2 * 60)  # 22 h left in the day window
    await service.create_capped_ticket(pool, new_ticket(), caps)

    with pytest.raises(FormSpendCapReached) as refused:
        await service.create_capped_ticket(pool, new_ticket(), caps)

    assert 22 * HOUR - 10 <= refused.value.retry_after_s <= 22 * HOUR


@pytest.mark.asyncio
async def test_a_cap_of_zero_turns_the_test_form_off(pool: AsyncConnectionPool) -> None:
    for caps in (FormSpendCaps(0, 100), FormSpendCaps(100, 0)):
        with pytest.raises(FormTurnedOff):
            await service.create_capped_ticket(pool, new_ticket(), caps)

    assert await count_tickets(pool) == 0


@pytest.mark.asyncio
async def test_a_repeated_message_id_at_the_cap_returns_the_existing_ticket(
    pool: AsyncConnectionPool,
) -> None:
    caps = FormSpendCaps(per_hour=1, per_day=100)
    message_id = f"repeat-{uuid4()}@dashboard.example"
    first = await service.create_capped_ticket(pool, new_ticket(message_id=message_id), caps)

    again = await service.create_capped_ticket(pool, new_ticket(message_id=message_id), caps)

    assert (again.created, again.ticket.id) == (False, first.ticket.id)


@pytest.mark.asyncio
async def test_other_sources_neither_count_nor_are_capped(pool: AsyncConnectionPool) -> None:
    caps = FormSpendCaps(per_hour=1, per_day=1)
    for _ in range(3):
        await service.create_ticket(pool, new_ticket(source="n8n"))

    assert (await service.create_capped_ticket(pool, new_ticket(), caps)).created


@pytest.mark.asyncio
async def test_concurrent_submissions_cannot_overshoot_the_cap(pool: AsyncConnectionPool) -> None:
    caps = FormSpendCaps(per_hour=3, per_day=100)

    results = await asyncio.gather(
        *(service.create_capped_ticket(pool, new_ticket(), caps) for _ in range(8)),
        return_exceptions=True,
    )

    refused = [result for result in results if isinstance(result, FormSpendCapReached)]
    assert len(refused) == 5
    assert await count_tickets(pool) == 3


# --- Spend caps, through the webhook ---------------------------------------------------


def email(**extra: str) -> dict[str, Any]:
    return {
        "message_id": f"<form-{uuid4()}@dashboard.example>",
        "from_email": "visitor@example.com",
        "subject": "Where is my order #1042?",
        "text": "Hi, when will order #1042 arrive?",
    } | extra


def test_the_test_form_answers_429_with_retry_after_at_the_cap(
    empty_database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    scheduled: list[UUID] = []

    async def no_agent_run(pool: Any, agent: Any, ticket_id: UUID, *, demo_mode: bool) -> None:
        scheduled.append(ticket_id)  # the cap is what is tested here, not the agent

    monkeypatch.setattr(service, "process_ticket", no_agent_run)
    settings = app_settings(empty_database, test_form_max_per_hour=1, test_form_max_per_day=10)

    with dashboard_client(create_app(settings)) as client:
        accepted = signed_post(client, "/webhooks/test-form", email())
        refused = signed_post(client, "/webhooks/test-form", email())
        from_n8n = signed_post(client, "/webhooks/email", email(source="n8n"))
        counts = client.get("/tickets/summary").json()
        detail = client.get(f"/tickets/{accepted.json()['ticket_id']}").json()
        app: FastAPI = client.app  # type: ignore[assignment]
        client.portal.call(app.state.intake.wait_idle)  # type: ignore[union-attr]

    assert accepted.status_code == 202
    assert refused.status_code == 429
    assert refused.json() == {"detail": "the test form's limit is reached; try again later"}
    assert 3590 <= int(refused.headers["Retry-After"]) <= HOUR
    assert from_n8n.status_code == 202  # n8n is never capped
    assert counts["total"] == 2
    assert len(scheduled) == 2
    assert detail["source"] == "test_form"  # set by the endpoint, not the caller


# --- GET /tickets/summary ---------------------------------------------------------------


def insert_ticket(
    conn: psycopg.Connection,
    status: str,
    reply: str = "none",
    source: TicketSource = "n8n",
    **extra: Any,
) -> UUID:
    """A ticket row in a given state, written directly (the agent is not the point here)."""
    approved = status in ("approved", "auto_approved")
    row = conn.execute(
        """
        INSERT INTO tickets (message_id, customer_email, subject, body, source, received_at,
                             status, final_reply, error, reply_status, reply_claim_id,
                             reply_claimed_at, reply_sent_at, reply_error)
        VALUES (%(message_id)s, 'visitor@example.com', 'Subject', 'Body', %(source)s, now(),
                %(status)s, %(final_reply)s, %(error)s, %(reply)s, %(claim_id)s,
                %(claimed_at)s, %(sent_at)s, %(reply_error)s)
        RETURNING id
        """,
        {
            "source": source,
            "message_id": f"count-{uuid4()}",
            "status": status,
            "final_reply": "Hello." if approved else None,
            "error": "agent run failed (Timeout)" if status == "failed" else None,
            "reply": reply,
            "claim_id": uuid4() if reply == "sending" else None,
            "claimed_at": extra.get("claimed_at"),
            "sent_at": datetime.now(UTC) if reply == "sent" else None,
            "reply_error": "mailbox full" if reply == "failed" else None,
        },
    ).fetchone()
    assert row is not None
    return UUID(str(row[0]))


def test_the_summary_counts_tickets_by_status_and_replies_that_need_a_person(
    empty_database: str,
) -> None:
    with psycopg.connect(empty_database) as conn:
        for status in ("awaiting_approval", "awaiting_approval", "awaiting_approval", "failed"):
            insert_ticket(conn, status)
        insert_ticket(conn, "approved", reply="failed")
        insert_ticket(conn, "approved", reply="sent")
        insert_ticket(conn, "auto_approved", reply="sending", claimed_at=datetime.now(UTC))
        stuck_since = conn.execute("SELECT now() - interval '16 minutes'").fetchone()
        assert stuck_since is not None
        insert_ticket(conn, "auto_approved", reply="sending", claimed_at=stuck_since[0])
    settings = Settings(
        database_url=empty_database,
        llm_mock=True,
        app_env="test",
        dashboard_api_token=TEST_DASHBOARD_SECRET,
    )

    with dashboard_client(create_app(settings)) as client:
        response = client.get("/tickets/summary")

    assert response.status_code == 200
    assert response.json() == {
        "total": 8,
        "by_status": {
            "received": 0,
            "processing": 0,
            "awaiting_approval": 3,
            "auto_approved": 2,
            "approved": 2,
            "rejected": 0,
            "failed": 1,
        },
        "replies_failed": 1,
        "replies_stuck": 1,
    }


# --- POST /tickets/{id}/reprocess -------------------------------------------------------


def app_settings(database: str, **changes: Any) -> Settings:
    values: dict[str, Any] = {
        "database_url": database,
        "llm_mock": True,
        "app_env": "test",
        "webhook_secret": TEST_WEBHOOK_SECRET,
        "outbox_secret": TEST_OUTBOX_SECRET,
        "test_form_secret": TEST_FORM_SECRET,
        "dashboard_api_token": TEST_DASHBOARD_SECRET,
    }
    return Settings(**(values | changes))


def test_a_failed_webhook_ticket_can_be_sent_back_to_the_agent(
    empty_database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    scheduled: list[UUID] = []

    async def record_run(pool: Any, agent: Any, ticket_id: UUID, *, demo_mode: bool) -> None:
        scheduled.append(ticket_id)

    with psycopg.connect(empty_database) as conn:
        from_form = insert_ticket(conn, "failed", source="test_form")
        from_demo = insert_ticket(conn, "failed", source="demo")
        waiting = insert_ticket(conn, "awaiting_approval", source="n8n")
    monkeypatch.setattr(service, "process_ticket", record_run)

    with dashboard_client(create_app(app_settings(empty_database))) as client:
        accepted = client.post(f"/tickets/{from_form}/reprocess", headers=ACTOR_HEADERS)
        app: FastAPI = client.app  # type: ignore[assignment]
        client.portal.call(app.state.intake.wait_idle)  # type: ignore[union-attr]
        not_webhook = client.post(f"/tickets/{from_demo}/reprocess", headers=ACTOR_HEADERS)
        not_failed = client.post(f"/tickets/{waiting}/reprocess", headers=ACTOR_HEADERS)
        missing = client.post(f"/tickets/{uuid4()}/reprocess", headers=ACTOR_HEADERS)

    assert accepted.status_code == 202
    body = accepted.json()
    assert (body["status"], body["reprocessed_by"]) == ("failed", TEST_ACTOR)
    assert body["reprocessed_at"] is not None
    assert scheduled == [from_form]
    assert not_webhook.status_code == 409
    assert "source is demo" in not_webhook.json()["detail"]
    assert not_failed.status_code == 409
    assert "ticket is awaiting_approval" in not_failed.json()["detail"]
    assert missing.status_code == 404


def test_reprocessing_a_test_form_ticket_counts_against_its_caps(
    empty_database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def no_agent_run(pool: Any, agent: Any, ticket_id: UUID, *, demo_mode: bool) -> None:
        return None

    with psycopg.connect(empty_database) as conn:
        first, second = (insert_ticket(conn, "failed", source="test_form") for _ in range(2))
        from_n8n = insert_ticket(conn, "failed", source="n8n")
    monkeypatch.setattr(service, "process_ticket", no_agent_run)
    settings = app_settings(empty_database, test_form_max_per_hour=1)

    with dashboard_client(create_app(settings)) as client:
        allowed = client.post(f"/tickets/{first}/reprocess", headers=ACTOR_HEADERS)
        refused = client.post(f"/tickets/{second}/reprocess", headers=ACTOR_HEADERS)
        uncapped = client.post(f"/tickets/{from_n8n}/reprocess", headers=ACTOR_HEADERS)
        refused_detail = client.get(f"/tickets/{second}").json()
    off = app_settings(empty_database, test_form_max_per_day=0)
    with dashboard_client(create_app(off)) as client:
        turned_off = client.post(f"/tickets/{second}/reprocess", headers=ACTOR_HEADERS)

    assert allowed.status_code == 202
    assert refused.status_code == 429
    assert 3590 <= int(refused.headers["Retry-After"]) <= HOUR
    assert refused_detail["reprocessed_by"] is None  # a refused reprocess records nothing
    assert uncapped.status_code == 202  # n8n tickets are never capped
    assert turned_off.status_code == 503
    assert turned_off.json() == {"detail": "the test form is turned off"}
    with psycopg.connect(empty_database) as conn:
        runs = conn.execute("SELECT ticket_id FROM test_form_runs").fetchall()
    assert [UUID(str(ticket_id)) for (ticket_id,) in runs] == [first]


def test_reprocess_while_shutting_down_is_refused_and_records_nothing(
    empty_database: str,
) -> None:
    with psycopg.connect(empty_database) as conn:
        failed = insert_ticket(conn, "failed", source="n8n")

    with dashboard_client(create_app(app_settings(empty_database))) as client:
        app: FastAPI = client.app  # type: ignore[assignment]
        client.portal.call(app.state.intake.close)  # type: ignore[union-attr]
        response = client.post(f"/tickets/{failed}/reprocess", headers=ACTOR_HEADERS)
        detail = client.get(f"/tickets/{failed}").json()

    assert response.status_code == 503
    assert response.json() == {"detail": "the API is shutting down; try again"}
    assert detail["reprocessed_by"] is None


@pytest.mark.asyncio
async def test_a_double_click_on_reprocess_runs_the_agent_once(
    pool: AsyncConnectionPool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both clicks are accepted, but the runner and the atomic claim start one run."""
    runs: list[UUID] = []

    async def slow_run(
        pool: AsyncConnectionPool, agent: Any, claimed: Any, *, demo_mode: bool
    ) -> Any:
        runs.append(claimed.id)
        await asyncio.sleep(0.2)
        return claimed

    monkeypatch.setattr(service, "_run_agent", slow_run)
    caps = FormSpendCaps(per_hour=10, per_day=10)
    async with pool.connection() as conn:
        cursor = await conn.execute(
            "INSERT INTO tickets (message_id, customer_email, subject, body, source, "
            "received_at, status, error) VALUES (%s, 'visitor@example.com', 'S', 'B', 'n8n', "
            "now(), 'failed', 'agent run failed (Timeout)') RETURNING id",
            (f"double-{uuid4()}",),
        )
        row = await cursor.fetchone()
    assert row is not None
    ticket_id = UUID(str(row[0]))
    runner = IntakeRunner(pool, agent=None, max_concurrency=2, demo_mode=False)  # type: ignore[arg-type]

    clicks = await asyncio.gather(
        *(
            service.mark_for_reprocessing(pool, ticket_id, requested_by=TEST_ACTOR, caps=caps)
            for _ in range(2)
        )
    )
    for ticket in clicks:
        runner.schedule(ticket.id)
    # Even two runs started side by side (two API instances) claim the ticket only once.
    await asyncio.gather(
        *(service.process_ticket(pool, None, ticket_id, demo_mode=False) for _ in range(2))  # type: ignore[arg-type]
    )
    await runner.wait_idle()
    await runner.close()

    assert runs == [ticket_id]


# --- GET /dashboard/config --------------------------------------------------------------


def test_the_dashboard_config_shows_safe_settings(empty_database: str) -> None:
    settings = app_settings(empty_database, auto_approve_threshold=0.9, test_form_max_per_hour=5)

    with dashboard_client(create_app(settings)) as client:
        response = client.get("/dashboard/config")

    assert response.status_code == 200
    body = response.json()
    resets_at = body["llm_budget"].pop("resets_at")
    assert body == {
        "auto_approve_threshold": 0.9,
        "llm_mock": True,
        "test_form_max_per_hour": 5,
        "test_form_max_per_day": 200,
        "demo_mode": False,
        "demo_reset_at": None,
        "llm_budget": {
            "daily_budget_usd": 1.0,
            "applies": False,
            "spent_today_usd": None,  # mock mode does not read the spend
            "unpriced_calls_today": None,
            "reached": False,
        },
    }
    assert datetime.fromisoformat(resets_at).time() == datetime.min.time()  # 00:00 UTC


# --- seed_demo --extra ------------------------------------------------------------------


def test_extra_demo_tickets_are_varied_deterministic_and_idempotent(database: str) -> None:
    settings = app_settings(database)

    async def ingest() -> None:
        async with await psycopg.AsyncConnection.connect(database) as conn:
            await ingest_policies(
                conn, MOCK_EMBEDDING_MODEL, lambda texts: embed_texts(texts, settings)
            )

    asyncio.run(ingest())
    first = asyncio.run(seed_demo_tickets(settings, extra=22))
    again = asyncio.run(seed_demo_tickets(settings, extra=22))

    assert len(first) == len(DEMO_TICKETS) + 22
    assert all(created for _, created in first)
    assert not any(created for _, created in again)
    assert [ticket.id for ticket, _ in first] == [ticket.id for ticket, _ in again]
    extra = [ticket for ticket, _ in first[len(DEMO_TICKETS) :]]
    statuses = {ticket.status for ticket in extra}
    assert {"auto_approved", "awaiting_approval", "failed"} <= statuses
    assert {ticket.category for ticket in extra} >= {"order_status", "refund", "return"}
    lookups = {ticket.order_lookup for ticket in extra}
    assert {"found", "not_found", "email_mismatch"} <= lookups
    assert max(len(ticket.body) for ticket in extra) > 1000  # a long email
    failed = [ticket for ticket in extra if ticket.status == "failed"]
    assert all("simulated" in (ticket.error or "") for ticket in failed)
    # Demo tickets are never emailed, so no reply delivery state ever appears.
    assert {ticket.reply_status for ticket in extra} == {"none"}
    # The same index is always the same email.
    assert extra_demo_tickets(3, SeedOrdersProvider().all_orders()) == extra_demo_tickets(
        3, SeedOrdersProvider().all_orders()
    )
