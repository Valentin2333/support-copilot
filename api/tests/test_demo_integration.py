"""Milestone 9 against a real PostgreSQL: the daily LLM budget, demo mode's no-email
rule, the daily demo reset and what GET /dashboard/config reports about them.

A scratch database of its own (created and dropped here): the budget sums every row of
`llm_calls`, the outbox claims any pending reply and the reset deletes every ticket.
Costs are simulated by inserting call-log rows; no model is ever called. Start the server
with `docker compose up -d db`; without it these tests skip locally and fail in CI.
"""

import asyncio
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, time, timedelta
from typing import Any, LiteralString
from uuid import UUID, uuid4

import psycopg
import pytest
import pytest_asyncio
from psycopg_pool import AsyncConnectionPool
from pydantic import SecretStr

from app.agent.factory import create_ticket_agent
from app.agent.graph import TicketAgent
from app.agent.nodes import AgentDeps
from app.agent.schemas import HumanDecision
from app.config import Settings
from app.db import create_pool
from app.demo.reset import DEMO_RESET_LOCK_ID, reset_demo
from app.llm.call_log import INVALID_OUTPUT_ERROR
from app.llm.daily_budget import DailySpend, PostgresSpendLedger, daily_budget, spent_today
from app.llm.embeddings import MOCK_EMBEDDING_MODEL, embed_texts
from app.main import create_app
from app.orders.provider import SeedOrdersProvider
from app.outbox import service as outbox
from app.rag.ingest import ingest_policies
from app.tickets import repository as tickets_repository
from app.tickets import service
from app.tickets.models import NewTicket, Ticket, TicketSource
from app.tickets.process_pending import process_pending
from app.tickets.seed_demo import DEMO_TICKETS
from app.tickets.service import DEMO_REPLY_NOT_SENT
from tests.conftest import scratch_database
from tests.dashboard import ACTOR_HEADERS, TEST_ACTOR, TEST_DASHBOARD_SECRET, dashboard_client
from tests.fakes import ScriptedChat, fixed_search
from tests.signed import TEST_FORM_SECRET, TEST_OUTBOX_SECRET, TEST_WEBHOOK_SECRET, signed_post

pytestmark = pytest.mark.integration

ORDER_STATUS = ("Where is my order #1042?", "Hi, when will order #1042 arrive? Any tracking?")
REFUND = ("Refund for #1047", "One mug arrived chipped. I'd like my money back please.")
BUDGET_REACHED = "classify failed: daily LLM budget reached (resets at 00:00 UTC)"


@pytest.fixture(scope="module")
def database(database_url: str) -> Iterator[str]:
    """A scratch database, migrated and with the seed policies ingested (mock model)."""
    with scratch_database(database_url) as url:

        async def ingest() -> None:
            async with await psycopg.AsyncConnection.connect(url) as conn:
                await ingest_policies(
                    conn, MOCK_EMBEDDING_MODEL, lambda texts: embed_texts(texts, settings_for(url))
                )

        asyncio.run(ingest())
        yield url


@pytest.fixture
def empty_database(database: str) -> str:
    """No tickets, call-log rows, test-form runs or reports: each test starts from zero."""
    with psycopg.connect(database) as conn:
        for table in ("tickets", "llm_calls", "test_form_runs", "weekly_reports"):
            conn.execute(f"DELETE FROM {table}")  # noqa: S608 - fixed table names
    return database


@pytest_asyncio.fixture
async def pool(empty_database: str) -> AsyncIterator[AsyncConnectionPool]:
    connection_pool = create_pool(empty_database)
    await connection_pool.open(wait=True)
    try:
        yield connection_pool
    finally:
        await connection_pool.close()


def settings_for(database: str, **changes: Any) -> Settings:
    values: dict[str, Any] = {
        "database_url": database,
        "llm_mock": True,
        "app_env": "test",
        "webhook_secret": TEST_WEBHOOK_SECRET,
        "outbox_secret": TEST_OUTBOX_SECRET,
        "test_form_secret": TEST_FORM_SECRET,
        "dashboard_api_token": TEST_DASHBOARD_SECRET,
        "reports_enabled": False,
    }
    return Settings(**(values | changes))


def real_settings(database: str, **changes: Any) -> Settings:
    """Real mode with a fake key. The budget refuses every call before it is made."""
    return settings_for(
        database, llm_mock=False, openrouter_api_key=SecretStr("sk-test-not-a-real-key"), **changes
    )


def mock_agent(pool: AsyncConnectionPool, database: str) -> TicketAgent:
    return create_ticket_agent(pool, settings_for(database), SeedOrdersProvider())


def new_ticket(kind: tuple[str, str], source: TicketSource = "n8n") -> NewTicket:
    email = "emma.janssens@example.com" if kind == ORDER_STATUS else "aoife.byrne@example.com"
    return NewTicket(
        message_id=f"<demo-test-{uuid4()}@mail.example.com>",
        customer_email=email,
        subject=kind[0],
        body=kind[1],
        source=source,
        received_at=datetime.now(UTC),
    )


async def log_call(
    pool: AsyncConnectionPool,
    *,
    cost: float | None,
    is_mock: bool = False,
    tokens: int | None = 100,
    status: str = "ok",
    error_type: str = "Simulated",
    ticket_id: UUID | None = None,
    yesterday: bool = False,
) -> None:
    """A simulated call-log row."""
    start_of_today = datetime.combine(datetime.now(UTC).date(), time(), UTC)
    created_at = start_of_today - timedelta(hours=1) if yesterday else datetime.now(UTC)
    async with pool.connection() as conn:
        await conn.execute(
            """
            INSERT INTO llm_calls (ticket_id, purpose, model_requested, prompt_tokens,
                                   total_tokens, cost_usd, cost_source, latency_ms, status,
                                   error_type, is_mock, created_at)
            VALUES (%(ticket_id)s, 'classify', 'openrouter/test/model', %(tokens)s, %(tokens)s,
                    %(cost)s, CASE WHEN %(cost)s::numeric IS NULL THEN NULL
                                   WHEN %(is_mock)s THEN 'mock' ELSE 'provider' END,
                    120, %(status)s, CASE WHEN %(status)s <> 'ok' THEN %(error_type)s END,
                    %(is_mock)s, %(created_at)s)
            """,
            {
                "ticket_id": ticket_id,
                "tokens": tokens,
                "cost": cost,
                "status": status,
                "error_type": error_type,
                "is_mock": is_mock,
                "created_at": created_at,
            },
        )


async def current_spend(pool: AsyncConnectionPool) -> DailySpend:
    async with pool.connection() as conn:
        return await spent_today(conn)


async def scalar(pool: AsyncConnectionPool, query: LiteralString, *params: Any) -> Any:
    async with pool.connection() as conn:
        cursor = await conn.execute(query, params)
        row = await cursor.fetchone()
    assert row is not None
    return row[0]


# --- The daily LLM budget --------------------------------------------------------------


@pytest.mark.asyncio
async def test_todays_spend_counts_real_calls_and_unpriced_ones_that_may_have_been_billed(
    pool: AsyncConnectionPool,
) -> None:
    await log_call(pool, cost=0.30)
    await log_call(pool, cost=0.20)
    await log_call(pool, cost=None)  # answered, but no known price: counted at the estimate
    await log_call(pool, cost=None, tokens=None)  # answered without reporting usage
    await log_call(  # paid for, but the answer was unusable (and reported no usage)
        pool, cost=None, tokens=None, status="error", error_type=INVALID_OUTPUT_ERROR
    )
    await log_call(pool, cost=None, tokens=None, status="timeout")  # may have been billed
    await log_call(pool, cost=None, tokens=None, status="error")  # refused: not billed
    await log_call(pool, cost=0.0, is_mock=True)
    await log_call(pool, cost=5.0, yesterday=True)

    spend = await PostgresSpendLedger(pool).spent_today()

    assert spend.known_usd == pytest.approx(0.50)
    assert spend.unpriced_calls == 4
    assert spend.counted_usd == pytest.approx(0.54)


@pytest.mark.asyncio
async def test_at_the_budget_the_agent_run_fails_visibly_and_can_be_retried_later(
    pool: AsyncConnectionPool, empty_database: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import litellm

    async def provider_must_not_be_called(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("the model was called although the budget is reached")

    monkeypatch.setattr(litellm, "acompletion", provider_must_not_be_called)
    await log_call(pool, cost=1.0)  # today's spend is the whole default budget
    settings = real_settings(empty_database)
    created = await service.create_ticket(pool, new_ticket(ORDER_STATUS))
    agent = create_ticket_agent(pool, settings, SeedOrdersProvider())

    async with daily_budget(PostgresSpendLedger(pool)):
        failed = await service.process_ticket(pool, agent, created.ticket.id, demo_mode=False)

    assert failed.status == "failed"
    assert failed.error == BUDGET_REACHED
    assert failed.failure_reason == "llm_budget"
    assert failed.final_reply is None
    assert failed.reply_status == "none"
    # Retryable: an operator can reprocess it once the budget allows (here: the next day,
    # simulated by running it in mock mode).
    marked = await service.mark_for_reprocessing(
        pool,
        created.ticket.id,
        requested_by=TEST_ACTOR,
        caps=service.FormSpendCaps(per_hour=1, per_day=1),
    )
    assert marked.status == "failed"
    assert marked.failure_reason == "llm_budget"  # still failed until the new run starts
    retried = await service.process_ticket(
        pool, mock_agent(pool, empty_database), created.ticket.id, demo_mode=False
    )
    assert retried.status == "auto_approved"
    assert retried.failure_reason is None
    assert retried.error is None


@pytest.mark.asyncio
async def test_a_failure_for_another_reason_has_no_failure_reason(
    pool: AsyncConnectionPool, empty_database: str
) -> None:
    created = await service.create_ticket(pool, new_ticket(ORDER_STATUS))
    agent = TicketAgent(
        AgentDeps(
            chat=ScriptedChat(fail_on="classify"),
            orders=SeedOrdersProvider(),
            search_policies=fixed_search,
            auto_approve_threshold=0.85,
        )
    )

    failed = await service.process_ticket(pool, agent, created.ticket.id, demo_mode=False)

    assert failed.status == "failed"
    assert failed.error == "classify failed: classify: chat request failed (Timeout)"
    assert failed.failure_reason is None


def test_the_ticket_api_reports_the_failure_reason_in_rows_and_detail(
    empty_database: str,
) -> None:
    async def budget_failed_ticket() -> UUID:
        connection_pool = create_pool(empty_database)
        await connection_pool.open(wait=True)
        try:
            created = await service.create_ticket(connection_pool, new_ticket(ORDER_STATUS))
            async with connection_pool.connection() as conn:
                await tickets_repository.mark_failed(
                    conn, created.ticket.id, BUDGET_REACHED, "llm_budget"
                )
            return created.ticket.id
        finally:
            await connection_pool.close()

    ticket_id = asyncio.run(budget_failed_ticket())
    with dashboard_client(create_app(settings_for(empty_database))) as client:
        rows = client.get("/tickets", params={"status": "failed"}).json()["items"]
        detail = client.get(f"/tickets/{ticket_id}").json()

    assert [(row["id"], row["failure_reason"]) for row in rows] == [(str(ticket_id), "llm_budget")]
    assert detail["failure_reason"] == "llm_budget"


@pytest.mark.asyncio
async def test_only_a_failed_ticket_can_carry_a_failure_reason(pool: AsyncConnectionPool) -> None:
    created = await service.create_ticket(pool, new_ticket(ORDER_STATUS))

    with pytest.raises(psycopg.errors.CheckViolation):
        async with pool.connection() as conn:
            await conn.execute(
                "UPDATE tickets SET failure_reason = 'llm_budget' WHERE id = %s",
                (created.ticket.id,),
            )
    with pytest.raises(psycopg.errors.CheckViolation):
        async with pool.connection() as conn:
            await conn.execute(
                "UPDATE tickets SET status = 'failed', error = 'x', failure_reason = 'other' "
                "WHERE id = %s",
                (created.ticket.id,),
            )


def test_the_dashboard_config_reports_demo_mode_the_next_reset_and_the_budget(
    empty_database: str,
) -> None:
    settings = real_settings(empty_database, demo_mode=True, demo_reset_hour_utc=3)

    async def simulate_spend() -> None:
        connection_pool = create_pool(empty_database)
        await connection_pool.open(wait=True)
        try:
            await log_call(connection_pool, cost=0.75)
            await log_call(connection_pool, cost=None)
            await log_call(connection_pool, cost=0.25)
        finally:
            await connection_pool.close()

    asyncio.run(simulate_spend())
    with dashboard_client(create_app(settings)) as client:
        body = client.get("/dashboard/config").json()

    assert body["demo_mode"] is True
    reset_at = datetime.fromisoformat(body["demo_reset_at"])
    assert reset_at.time() == time(3)
    assert reset_at.tzinfo is not None
    assert timedelta(0) < reset_at - datetime.now(UTC) <= timedelta(days=1)
    budget = body["llm_budget"]
    assert budget["daily_budget_usd"] == 1.0
    assert budget["applies"] is True
    assert budget["spent_today_usd"] == pytest.approx(1.01)
    assert budget["unpriced_calls_today"] == 1
    assert budget["reached"] is True
    assert datetime.fromisoformat(budget["resets_at"]).time() == time(0)


# --- Demo mode: no email --------------------------------------------------------------------


@pytest.mark.asyncio
async def test_in_demo_mode_an_approved_email_reply_is_recorded_as_not_sent(
    pool: AsyncConnectionPool, empty_database: str
) -> None:
    agent = mock_agent(pool, empty_database)
    auto = await service.create_ticket(pool, new_ticket(ORDER_STATUS))
    waiting = await service.create_ticket(pool, new_ticket(REFUND))

    auto_approved = await service.process_ticket(pool, agent, auto.ticket.id, demo_mode=True)
    paused = await service.process_ticket(pool, agent, waiting.ticket.id, demo_mode=True)
    approved = await service.decide_ticket(
        pool,
        agent,
        paused.id,
        HumanDecision(action="approve"),
        decided_by=TEST_ACTOR,
        demo_mode=True,
    )

    for ticket in (auto_approved, approved):
        assert ticket.status in ("auto_approved", "approved")
        assert ticket.final_reply  # the reply is there, shown in the dashboard
        assert ticket.reply_status == "none"
        assert ticket.reply_error == DEMO_REPLY_NOT_SENT


async def reply_in_state(pool: AsyncConnectionPool, reply_status: str, claim_id: UUID) -> UUID:
    """An approved email reply stored directly in a delivery state (as if from before demo
    mode was turned on)."""
    claimed = reply_status in ("sending", "failed")
    async with pool.connection() as conn:
        cursor = await conn.execute(
            """
            INSERT INTO tickets (message_id, customer_email, subject, body, source, received_at,
                                 status, final_reply, decision_action, decided_by, decided_at,
                                 reply_status, reply_claim_id, reply_claimed_at, reply_error)
            VALUES (%(message_id)s, 'emma.janssens@example.com', 'Where is #1042?', 'Hello',
                    'n8n', now(), 'auto_approved', 'On its way.', 'auto', 'policy_gate', now(),
                    %(reply_status)s, %(claim_id)s, %(claimed_at)s, %(error)s)
            RETURNING id
            """,
            {
                "message_id": f"demo-outbox-{uuid4()}@mail.example.com",
                "reply_status": reply_status,
                "claim_id": claim_id if claimed else None,
                "claimed_at": datetime.now(UTC) - timedelta(hours=1) if claimed else None,
                "error": "earlier failure" if reply_status == "failed" else None,
            },
        )
        row = await cursor.fetchone()
    assert row is not None
    return UUID(str(row[0]))


async def reply_status_of(pool: AsyncConnectionPool, ticket_id: UUID) -> str:
    return str(await scalar(pool, "SELECT reply_status FROM tickets WHERE id = %s", ticket_id))


@pytest.mark.asyncio
async def test_in_demo_mode_the_outbox_hands_out_nothing_not_even_an_earlier_claim(
    pool: AsyncConnectionPool,
) -> None:
    earlier_claim = uuid4()
    pending = await reply_in_state(pool, "pending", uuid4())
    sending = await reply_in_state(pool, "sending", earlier_claim)

    assert await outbox.claim_replies(pool, uuid4(), 10, demo_mode=True) == []
    assert await outbox.claim_replies(pool, earlier_claim, 10, demo_mode=True) == []
    assert await reply_status_of(pool, pending) == "pending"  # untouched, never 'sending'
    assert await reply_status_of(pool, sending) == "sending"
    # The same queue outside demo mode, to show the claim above had work to refuse.
    claimed = await outbox.claim_replies(pool, uuid4(), 10, demo_mode=False)
    assert [reply.ticket_id for reply in claimed] == [pending]


@pytest.mark.asyncio
async def test_in_demo_mode_a_failed_or_stuck_reply_cannot_be_retried(
    pool: AsyncConnectionPool,
) -> None:
    failed = await reply_in_state(pool, "failed", uuid4())
    stuck = await reply_in_state(pool, "sending", uuid4())

    for ticket_id in (failed, stuck):
        with pytest.raises(outbox.RetryNotAllowed, match="demo mode"):
            await outbox.retry_reply(pool, ticket_id, retried_by=TEST_ACTOR, demo_mode=True)

    assert await reply_status_of(pool, failed) == "failed"
    assert await reply_status_of(pool, stuck) == "sending"


def test_in_demo_mode_the_http_claim_is_empty_and_retry_is_a_409(empty_database: str) -> None:
    async def queue() -> tuple[UUID, UUID]:
        connection_pool = create_pool(empty_database)
        await connection_pool.open(wait=True)
        try:
            pending = await reply_in_state(connection_pool, "pending", uuid4())
            failed = await reply_in_state(connection_pool, "failed", uuid4())
            return pending, failed
        finally:
            await connection_pool.close()

    pending, failed = asyncio.run(queue())
    app = create_app(settings_for(empty_database, demo_mode=True))
    with dashboard_client(app) as client:
        claim = signed_post(client, "/outbox/claim", {"claim_id": str(uuid4()), "limit": 10})
        retry = client.post(f"/tickets/{failed}/reply/retry", headers=ACTOR_HEADERS)
        ticket = client.get(f"/tickets/{pending}").json()

    assert claim.status_code == 200
    assert claim.json() == []
    assert retry.status_code == 409
    assert "demo mode" in retry.json()["detail"]
    assert ticket["reply_status"] == "pending"


def test_in_demo_mode_an_email_from_n8n_is_processed_but_its_reply_is_not_queued(
    empty_database: str,
) -> None:
    app = create_app(settings_for(empty_database, demo_mode=True))
    payload = {
        "message_id": f"<demo-n8n-{uuid4()}@mail.example.com>",
        "from_email": "emma.janssens@example.com",
        "subject": ORDER_STATUS[0],
        "text": ORDER_STATUS[1],
        "source": "n8n",
    }
    with dashboard_client(app) as client:
        accepted = signed_post(client, "/webhooks/email", payload)
        client.portal.call(app.state.intake.wait_idle)  # type: ignore[union-attr]
        ticket = client.get(f"/tickets/{accepted.json()['ticket_id']}").json()

    assert accepted.status_code == 202
    assert ticket["status"] == "auto_approved"
    assert ticket["reply_status"] == "none"
    assert ticket["reply_error"] == DEMO_REPLY_NOT_SENT


@pytest.mark.asyncio
async def test_in_demo_mode_a_decision_repaired_from_its_graph_is_not_queued_either(
    pool: AsyncConnectionPool, empty_database: str
) -> None:
    """The repair branch of decide_ticket (the graph has the decision, the row missed it)
    also follows demo mode."""
    agent = mock_agent(pool, empty_database)
    created = await service.create_ticket(pool, new_ticket(REFUND))
    paused = await service.process_ticket(pool, agent, created.ticket.id, demo_mode=True)
    await agent.resume(str(paused.id), HumanDecision(action="approve"), "Ana")

    with pytest.raises(service.TicketNotAwaitingApproval):
        await service.decide_ticket(
            pool,
            agent,
            paused.id,
            HumanDecision(action="reject"),
            decided_by="Ben",
            demo_mode=True,
        )

    repaired = await service.get_ticket(pool, paused.id, MOCK_EMBEDDING_MODEL)
    assert repaired.status == "approved"
    assert repaired.reply_status == "none"
    assert repaired.reply_error == DEMO_REPLY_NOT_SENT


@pytest.mark.asyncio
async def test_process_pending_follows_demo_mode(
    pool: AsyncConnectionPool, empty_database: str
) -> None:
    created = await service.create_ticket(pool, new_ticket(ORDER_STATUS))

    statuses = await process_pending(settings_for(empty_database, demo_mode=True))

    assert statuses == {"auto_approved": 1}
    ticket = await service.get_ticket(pool, created.ticket.id, MOCK_EMBEDDING_MODEL)
    assert ticket.reply_status == "none"
    assert ticket.reply_error == DEMO_REPLY_NOT_SENT


# --- The daily demo reset -------------------------------------------------------------------


async def ticket_ids(pool: AsyncConnectionPool) -> set[UUID]:
    async with pool.connection() as conn:
        cursor = await conn.execute("SELECT id FROM tickets")
        return {UUID(str(row[0])) for row in await cursor.fetchall()}


async def visitor_data(pool: AsyncConnectionPool, database: str) -> Ticket:
    """What a day of public demo leaves behind: a processed test-form ticket with its agent
    run, call-log rows, an old test-form run and a weekly report."""
    agent = mock_agent(pool, database)
    created = await service.create_ticket(pool, new_ticket(ORDER_STATUS, source="test_form"))
    ticket = await service.process_ticket(pool, agent, created.ticket.id, demo_mode=True)
    async with pool.connection() as conn:
        await conn.execute(
            "INSERT INTO test_form_runs (ticket_id) VALUES (%(id)s), (%(id)s)", {"id": ticket.id}
        )
        await conn.execute(
            "UPDATE test_form_runs SET started_at = now() - interval '2 days' "
            "WHERE id = (SELECT min(id) FROM test_form_runs)"
        )
        await conn.execute(
            "INSERT INTO weekly_reports (week_start, generated_at, is_complete, report_version, "
            "metrics, markdown) VALUES ('2020-01-06', now(), true, 1, '{}', '# old')"
        )
    await log_call(pool, cost=0.40, ticket_id=ticket.id)  # today, real: still counts
    await log_call(pool, cost=0.40, ticket_id=ticket.id, yesterday=True)
    await log_call(pool, cost=0.0, is_mock=True, ticket_id=ticket.id)
    await log_call(pool, cost=0.0, is_mock=True)  # a policy search, not tied to a ticket
    return ticket


@pytest.mark.asyncio
async def test_the_reset_deletes_every_ticket_and_its_data_and_reseeds_the_demo(
    pool: AsyncConnectionPool, empty_database: str
) -> None:
    visitor_ticket = await visitor_data(pool, empty_database)
    spend_before = await current_spend(pool)
    settings = settings_for(empty_database, demo_mode=True, reports_enabled=True)

    result = await reset_demo(
        settings, pool, mock_agent(pool, empty_database), seed=True, force=False
    )

    assert result.ran
    assert result.deleted_tickets == 1
    assert result.seeded_tickets == len(DEMO_TICKETS)
    seeded = await ticket_ids(pool)
    assert len(seeded) == len(DEMO_TICKETS)
    assert visitor_ticket.id not in seeded
    assert await scalar(pool, "SELECT count(*) FROM tickets WHERE source <> 'demo'") == 0
    # LangGraph threads: only the new tickets'.
    threads = await scalar(pool, "SELECT array_agg(DISTINCT thread_id) FROM checkpoints")
    assert {UUID(thread) for thread in threads} <= seeded
    # Call log: today's real call stays (detached) so the budget still counts it.
    assert await scalar(pool, "SELECT count(*) FROM llm_calls WHERE ticket_id IS NOT NULL") == 0
    assert await scalar(pool, "SELECT count(*) FROM llm_calls") == 2
    assert await current_spend(pool) == spend_before
    # Test-form runs: the one inside the 24-hour window keeps counting for the caps.
    assert await scalar(pool, "SELECT count(*) FROM test_form_runs") == 1
    assert await scalar(pool, "SELECT count(ticket_id) FROM test_form_runs") == 0
    # Weekly reports: the old one is gone; the due ones are rebuilt from the new data.
    weeks = await scalar(pool, "SELECT array_agg(week_start) FROM weekly_reports")
    assert weeks
    assert set(weeks) == set(result.reports)
    assert datetime(2020, 1, 6).date() not in weeks


@pytest.mark.asyncio
async def test_the_reset_is_idempotent(pool: AsyncConnectionPool, empty_database: str) -> None:
    settings = settings_for(empty_database, demo_mode=True)
    agent = mock_agent(pool, empty_database)

    first = await reset_demo(settings, pool, agent, seed=True, force=False)
    second = await reset_demo(settings, pool, agent, seed=True, force=False)

    assert first.seeded_tickets == second.seeded_tickets == len(DEMO_TICKETS)
    assert second.deleted_tickets == len(DEMO_TICKETS)
    assert len(await ticket_ids(pool)) == len(DEMO_TICKETS)


@pytest.mark.asyncio
async def test_without_the_seed_the_reset_only_deletes(
    pool: AsyncConnectionPool, empty_database: str
) -> None:
    await visitor_data(pool, empty_database)
    settings = settings_for(empty_database, demo_mode=True)

    result = await reset_demo(
        settings, pool, mock_agent(pool, empty_database), seed=False, force=False
    )

    assert result.ran
    assert result.seeded_tickets is None
    assert await ticket_ids(pool) == set()


@pytest.mark.asyncio
async def test_a_reset_running_elsewhere_makes_this_one_skip(
    pool: AsyncConnectionPool, empty_database: str
) -> None:
    visitor_ticket = await visitor_data(pool, empty_database)
    settings = settings_for(empty_database, demo_mode=True)

    with psycopg.connect(empty_database, autocommit=True) as other_instance:
        other_instance.execute("SELECT pg_advisory_lock(%s)", (DEMO_RESET_LOCK_ID,))
        result = await reset_demo(
            settings, pool, mock_agent(pool, empty_database), seed=True, force=False
        )

    assert not result.ran
    assert await ticket_ids(pool) == {visitor_ticket.id}
