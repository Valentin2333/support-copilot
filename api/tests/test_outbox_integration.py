"""The outbox against a real PostgreSQL: which replies become pending, claims (SKIP
LOCKED, idempotent claim_id), results, retries and the migration's backfill.

A claim takes any pending reply in the database, so these tests run in a scratch
database of their own (created and dropped here), and each test starts with an empty
queue. Start the server with `docker compose up -d db`; without it these tests skip
locally and fail in CI.
"""

import asyncio
import shutil
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
import pytest_asyncio
from psycopg_pool import AsyncConnectionPool

from app.agent.factory import create_ticket_agent
from app.agent.schemas import HumanDecision
from app.config import Settings
from app.db import create_pool
from app.llm.embeddings import MOCK_EMBEDDING_MODEL, embed_texts
from app.main import create_app
from app.migrate import MIGRATIONS_DIR, run_migrations
from app.orders.provider import SeedOrdersProvider
from app.outbox import repository as outbox_repository
from app.outbox import service as outbox
from app.outbox.models import ResultReport
from app.rag.ingest import ingest_policies
from app.stats.queries import collect_stats
from app.tickets import service
from app.tickets.models import NewTicket, TicketSource
from tests.conftest import scratch_database
from tests.dashboard import ACTOR_HEADERS, TEST_ACTOR, TEST_DASHBOARD_SECRET, dashboard_client
from tests.signed import TEST_OUTBOX_SECRET, TEST_WEBHOOK_SECRET, signed_post

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def settings(database_url: str) -> Iterator[Settings]:
    """A scratch database, migrated and with the seed policies ingested."""
    with scratch_database(database_url) as url:
        mock_settings = Settings(
            database_url=url,
            llm_mock=True,
            app_env="test",
            webhook_secret=TEST_WEBHOOK_SECRET,
            outbox_secret=TEST_OUTBOX_SECRET,
            dashboard_api_token=TEST_DASHBOARD_SECRET,
        )

        async def ingest() -> None:
            async with await psycopg.AsyncConnection.connect(url) as conn:
                await ingest_policies(
                    conn, MOCK_EMBEDDING_MODEL, lambda texts: embed_texts(texts, mock_settings)
                )

        asyncio.run(ingest())
        yield mock_settings


@pytest_asyncio.fixture
async def pool(settings: Settings) -> AsyncIterator[AsyncConnectionPool]:
    connection_pool = create_pool(settings.database_url)
    await connection_pool.open(wait=True)
    try:
        # Each test starts with an empty queue (earlier tests leave pending replies).
        async with connection_pool.connection() as conn:
            await conn.execute(
                "UPDATE tickets SET reply_status = 'none' WHERE reply_status = 'pending'"
            )
        yield connection_pool
    finally:
        await connection_pool.close()


async def approved_reply(
    pool: AsyncConnectionPool,
    *,
    subject: str = "Where is my order #1042?",
    decided_minutes_ago: float = 0,
    reply_status: str = "pending",
    source: TicketSource = "n8n",
) -> UUID:
    """An auto-approved ticket with a reply in the given delivery state, stored directly
    (no agent run)."""
    async with pool.connection() as conn:
        cursor = await conn.execute(
            """
            INSERT INTO tickets (message_id, customer_email, subject, body, source, received_at,
                                 status, final_reply, decision_action, decided_by, decided_at,
                                 reply_status, reply_claim_id, reply_claimed_at, reply_sent_at,
                                 reply_error)
            VALUES (%(message_id)s, 'emma.janssens@example.com', %(subject)s, 'Hello', %(source)s,
                    now(), 'auto_approved', %(reply)s, 'auto', 'policy_gate', %(decided_at)s,
                    %(reply_status)s,
                    CASE WHEN %(reply_status)s <> 'none' AND %(reply_status)s <> 'pending'
                         THEN gen_random_uuid() END,
                    CASE WHEN %(reply_status)s <> 'none' AND %(reply_status)s <> 'pending'
                         THEN now() END,
                    CASE WHEN %(reply_status)s = 'sent' THEN now() END,
                    CASE WHEN %(reply_status)s = 'failed' THEN 'earlier failure' END)
            RETURNING id
            """,
            {
                "message_id": f"outbox-{uuid4()}@mail.example.com",
                "subject": subject,
                "source": source,
                "reply": f"Reply to {subject}",
                "decided_at": datetime.now(UTC) - timedelta(minutes=decided_minutes_ago),
                "reply_status": reply_status,
            },
        )
        row = await cursor.fetchone()
    assert row is not None
    return UUID(str(row[0]))


async def delivery(pool: AsyncConnectionPool, ticket_id: UUID) -> dict[str, Any]:
    async with pool.connection() as conn:
        cursor = await conn.execute(
            "SELECT reply_status, reply_claim_id, reply_claimed_at, reply_sent_at, reply_error "
            "FROM tickets WHERE id = %s",
            (ticket_id,),
        )
        row = await cursor.fetchone()
    assert row is not None
    keys = ("status", "claim_id", "claimed_at", "sent_at", "error")
    return dict(zip(keys, row, strict=True))


def ids(replies: list[Any]) -> list[UUID]:
    return [reply.ticket_id for reply in replies]


# --- Which replies become pending -------------------------------------------------


def new_ticket(subject: str, body: str, source: TicketSource, email: str) -> NewTicket:
    return NewTicket(
        message_id=f"<outbox-{uuid4()}@mail.example.com>",
        customer_email=email,
        subject=subject,
        body=body,
        source=source,
    )


ORDER_STATUS = ("Where is my order #1042?", "Hi, when will order #1042 arrive? Any tracking?")
REFUND = ("Refund for #1047", "One mug arrived chipped. I'd like my money back please.")


async def processed(
    pool: AsyncConnectionPool, settings: Settings, kind: tuple[str, str], source: TicketSource
) -> Any:
    email = "emma.janssens@example.com" if kind == ORDER_STATUS else "aoife.byrne@example.com"
    created = await service.create_ticket(pool, new_ticket(*kind, source=source, email=email))
    agent = create_ticket_agent(pool, settings, SeedOrdersProvider())
    return await service.process_ticket(pool, agent, created.ticket.id, demo_mode=False)


@pytest.mark.asyncio
async def test_only_an_auto_approved_email_ticket_is_queued(
    pool: AsyncConnectionPool, settings: Settings
) -> None:
    from_email = await processed(pool, settings, ORDER_STATUS, "n8n")
    from_test_form = await processed(pool, settings, ORDER_STATUS, "test_form")
    from_demo = await processed(pool, settings, ORDER_STATUS, "demo")
    from_eval = await processed(pool, settings, ORDER_STATUS, "eval")

    assert {t.status for t in (from_email, from_test_form, from_demo, from_eval)} == {
        "auto_approved"
    }
    assert from_email.reply_status == "pending"
    # The test form's reply is shown in the dashboard only; demo and eval tickets have
    # made-up addresses. None of them is ever emailed.
    assert from_test_form.reply_status == "none"
    assert from_demo.reply_status == "none"
    assert from_eval.reply_status == "none"


@pytest.mark.asyncio
async def test_a_reply_approved_or_edited_by_a_person_is_queued_a_rejected_one_is_not(
    pool: AsyncConnectionPool, settings: Settings
) -> None:
    agent = create_ticket_agent(pool, settings, SeedOrdersProvider())
    waiting = [await processed(pool, settings, REFUND, "n8n") for _ in range(3)]
    assert all(t.status == "awaiting_approval" and t.reply_status == "none" for t in waiting)

    edit = HumanDecision(action="edit", reply_text="We will call you.")
    approved = await service.decide_ticket(
        pool,
        agent,
        waiting[0].id,
        HumanDecision(action="approve"),
        decided_by=TEST_ACTOR,
        demo_mode=False,
    )
    edited = await service.decide_ticket(
        pool, agent, waiting[1].id, edit, decided_by=TEST_ACTOR, demo_mode=False
    )
    rejected = await service.decide_ticket(
        pool,
        agent,
        waiting[2].id,
        HumanDecision(action="reject"),
        decided_by=TEST_ACTOR,
        demo_mode=False,
    )

    assert (approved.status, approved.reply_status) == ("approved", "pending")
    assert (edited.status, edited.reply_status) == ("approved", "pending")
    assert (rejected.status, rejected.reply_status) == ("rejected", "none")

    claimed = await outbox.claim_replies(pool, uuid4(), 20, demo_mode=False)
    assert set(ids(claimed)) == {approved.id, edited.id}
    assert {reply.text for reply in claimed} == {approved.final_reply, "We will call you."}


@pytest.mark.asyncio
async def test_the_database_refuses_to_queue_what_must_never_be_sent(
    pool: AsyncConnectionPool,
) -> None:
    demo = await approved_reply(pool, source="demo", reply_status="none")
    test_form = await approved_reply(pool, source="test_form", reply_status="none")
    async with pool.connection() as conn:
        waiting = await conn.execute(
            "INSERT INTO tickets (message_id, customer_email, subject, body, source, "
            "received_at, status) VALUES (%s, 'a@example.com', 's', 'b', 'n8n', now(), "
            "'awaiting_approval') RETURNING id",
            (f"outbox-{uuid4()}",),
        )
        waiting_row = await waiting.fetchone()
    assert waiting_row is not None

    for ticket_id in (demo, test_form, waiting_row[0]):
        with pytest.raises(psycopg.errors.CheckViolation):
            async with pool.connection() as conn:
                await conn.execute(
                    "UPDATE tickets SET reply_status = 'pending' WHERE id = %s", (ticket_id,)
                )


def test_the_migration_backfills_existing_approved_tickets_to_none(
    database_url: str, tmp_path: Path
) -> None:
    """Tickets approved before the outbox existed are never emailed."""
    before_outbox = tmp_path / "migrations"
    before_outbox.mkdir()
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if path.name < "0005":
            shutil.copy(path, before_outbox / path.name)

    with scratch_database(database_url, before_outbox) as url:
        with psycopg.connect(url) as conn:
            conn.execute(
                "INSERT INTO tickets (message_id, customer_email, subject, body, source, "
                "received_at, status, final_reply, decision_action, decided_by, decided_at) "
                "VALUES ('old-1', 'a@example.com', 's', 'b', 'n8n', now(), 'approved', "
                "'Old reply', 'approve', 'staff', now())"
            )
        applied = run_migrations(url)
        with psycopg.connect(url) as conn:
            row = conn.execute("SELECT reply_status FROM tickets").fetchone()

    assert "0005_reply_outbox.sql" in applied
    assert row == ("none",)


# --- Claims -----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_claim_hands_out_pending_replies_oldest_first(pool: AsyncConnectionPool) -> None:
    newer = await approved_reply(pool, subject="Re: Second", decided_minutes_ago=1)
    older = await approved_reply(pool, subject="First", decided_minutes_ago=2)
    claim_id = uuid4()

    claimed = await outbox.claim_replies(pool, claim_id, 10, demo_mode=False)

    assert ids(claimed) == [older, newer]
    first = claimed[0]
    assert first.to == "emma.janssens@example.com"
    assert first.subject == "Re: First"
    assert claimed[1].subject == "Re: Second"  # not "Re: Re: Second"
    assert first.text == "Reply to First"
    assert first.in_reply_to.startswith("outbox-")
    state = await delivery(pool, older)
    assert (state["status"], state["claim_id"]) == ("sending", claim_id)
    assert state["claimed_at"] is not None


@pytest.mark.asyncio
async def test_a_claim_takes_only_pending_replies_up_to_the_limit(
    pool: AsyncConnectionPool,
) -> None:
    pending = [await approved_reply(pool, decided_minutes_ago=10 - i) for i in range(3)]
    for other_status in ("none", "sending", "sent", "failed"):
        await approved_reply(pool, reply_status=other_status, decided_minutes_ago=60)

    first = await outbox.claim_replies(pool, uuid4(), 2, demo_mode=False)
    second = await outbox.claim_replies(pool, uuid4(), 2, demo_mode=False)
    third = await outbox.claim_replies(pool, uuid4(), 2, demo_mode=False)

    assert ids(first) == pending[:2]
    assert ids(second) == pending[2:]
    assert third == []


@pytest.mark.asyncio
async def test_repeating_a_claim_id_returns_its_batch_and_claims_nothing_new(
    pool: AsyncConnectionPool,
) -> None:
    batch = [await approved_reply(pool, decided_minutes_ago=5 - i) for i in range(2)]
    claim_id = uuid4()

    first = await outbox.claim_replies(pool, claim_id, 2, demo_mode=False)
    later = await approved_reply(pool)
    repeat = await outbox.claim_replies(pool, claim_id, 2, demo_mode=False)

    assert ids(first) == ids(repeat) == batch
    assert repeat == first

    # Once a result is in, a repeat only returns what still waits for one.
    await outbox.record_result(pool, batch[0], ResultReport(claim_id=claim_id, sent=True))
    assert ids(await outbox.claim_replies(pool, claim_id, 2, demo_mode=False)) == [batch[1]]
    assert ids(await outbox.claim_replies(pool, uuid4(), 2, demo_mode=False)) == [later]


@pytest.mark.asyncio
async def test_the_same_claim_sent_twice_at_once_claims_once(pool: AsyncConnectionPool) -> None:
    replies = [await approved_reply(pool, decided_minutes_ago=5 - i) for i in range(3)]
    claim_id = uuid4()

    first, second = await asyncio.gather(
        outbox.claim_replies(pool, claim_id, 1, demo_mode=False),
        outbox.claim_replies(pool, claim_id, 1, demo_mode=False),
    )

    assert ids(first) == ids(second) == replies[:1]
    assert (await delivery(pool, replies[1]))["status"] == "pending"


@pytest.mark.asyncio
async def test_concurrent_claims_never_share_a_reply(pool: AsyncConnectionPool) -> None:
    replies = {await approved_reply(pool) for _ in range(4)}

    batches = await asyncio.gather(
        *(outbox.claim_replies(pool, uuid4(), 1, demo_mode=False) for _ in range(4))
    )

    claimed = [ticket_id for batch in batches for ticket_id in ids(batch)]
    assert sorted(claimed) == sorted(replies)


@pytest.mark.asyncio
async def test_a_claim_skips_replies_locked_by_another_claim(pool: AsyncConnectionPool) -> None:
    first = await approved_reply(pool, decided_minutes_ago=2)
    second = await approved_reply(pool, decided_minutes_ago=1)

    async with pool.connection() as holder, holder.transaction(force_rollback=True):
        # Another claim holds the oldest reply and has not committed yet.
        held = await outbox_repository.claim_pending(holder, uuid4(), 1)
        assert [row["id"] for row in held] == [first]

        # It does not wait for that claim, and does not get its reply.
        claimed = await asyncio.wait_for(
            outbox.claim_replies(pool, uuid4(), 5, demo_mode=False), timeout=5
        )
        assert ids(claimed) == [second]

    # The other claim rolled back: the reply is pending again.
    assert ids(await outbox.claim_replies(pool, uuid4(), 5, demo_mode=False)) == [first]


# --- Results (through the signed API) ---------------------------------------------


@pytest.mark.asyncio
async def test_results(pool: AsyncConnectionPool, settings: Settings) -> None:
    to_send = await approved_reply(pool, decided_minutes_ago=3)
    to_fail = await approved_reply(pool, decided_minutes_ago=2)
    unclaimed_id = await approved_reply(pool, decided_minutes_ago=1)
    claim_id = uuid4()
    await outbox.claim_replies(pool, claim_id, 2, demo_mode=False)
    sent = {"claim_id": str(claim_id), "sent": True}
    failed = {"claim_id": str(claim_id), "sent": False, "error": "550 5.1.1\r\nUser unknown"}

    def calls() -> list[Any]:
        with dashboard_client(create_app(settings)) as client:
            return [
                signed_post(client, f"/outbox/{to_send}/result", sent),
                signed_post(client, f"/outbox/{to_send}/result", sent),  # repeated
                signed_post(client, f"/outbox/{to_send}/result", failed),  # contradicts
                signed_post(client, f"/outbox/{to_fail}/result", failed),
                signed_post(client, f"/outbox/{to_fail}/result", failed),  # repeated
                signed_post(client, f"/outbox/{to_fail}/result", sent),  # contradicts
                signed_post(  # another claim
                    client, f"/outbox/{to_send}/result", sent | {"claim_id": str(uuid4())}
                ),
                signed_post(client, f"/outbox/{unclaimed_id}/result", sent),  # never claimed
                signed_post(client, f"/outbox/{uuid4()}/result", sent),  # no such ticket
            ]

    responses = await asyncio.to_thread(calls)

    codes = [response.status_code for response in responses]
    assert codes == [200, 200, 409, 200, 200, 409, 409, 409, 404]
    assert responses[0].json()["reply_status"] == "sent"
    assert responses[0].json()["reply_sent_at"] is not None
    assert responses[1].json() == responses[0].json()  # a repeat changes nothing
    assert responses[3].json()["reply_status"] == "failed"
    assert responses[3].json()["reply_error"] == "550 5.1.1 User unknown"
    assert responses[4].json() == responses[3].json()
    assert responses[2].json() == {"detail": "the reply is already sent"}
    assert responses[6].json() == {"detail": "this reply is not claimed under that claim_id"}
    assert (await delivery(pool, unclaimed_id))["status"] == "pending"


@pytest.mark.asyncio
async def test_a_long_send_error_is_stored_short(pool: AsyncConnectionPool) -> None:
    ticket_id = await approved_reply(pool)
    claim_id = uuid4()
    await outbox.claim_replies(pool, claim_id, 1, demo_mode=False)

    result = await outbox.record_result(
        pool, ticket_id, ResultReport(claim_id=claim_id, sent=False, error="x" * 10_000)
    )

    assert result.reply_status == "failed"
    assert result.reply_error == "x" * 300


# --- Retry (dashboard) ------------------------------------------------------------


@pytest.mark.asyncio
async def test_retry(pool: AsyncConnectionPool, settings: Settings) -> None:
    failed = await approved_reply(pool, decided_minutes_ago=4)
    stuck = await approved_reply(pool, decided_minutes_ago=3)
    fresh = await approved_reply(pool, decided_minutes_ago=2)
    sent = await approved_reply(pool, decided_minutes_ago=1)
    nothing = await approved_reply(pool, reply_status="none")
    claim_id = uuid4()
    await outbox.claim_replies(pool, claim_id, 4, demo_mode=False)
    await outbox.record_result(pool, failed, ResultReport(claim_id=claim_id, sent=False))
    await outbox.record_result(pool, sent, ResultReport(claim_id=claim_id, sent=True))
    async with pool.connection() as conn:
        await conn.execute(
            "UPDATE tickets SET reply_claimed_at = now() - interval '16 minutes' WHERE id = %s",
            (stuck,),
        )

    def calls() -> list[Any]:
        with dashboard_client(create_app(settings)) as client:
            retries = [
                client.post(f"/tickets/{ticket_id}/reply/retry", headers=ACTOR_HEADERS)
                for ticket_id in (failed, stuck, fresh, sent, nothing, uuid4())
            ]
            late_result = signed_post(
                client, f"/outbox/{stuck}/result", {"claim_id": str(claim_id), "sent": True}
            )
            return [*retries, late_result]

    responses = await asyncio.to_thread(calls)

    codes = [response.status_code for response in responses]
    assert codes == [200, 200, 409, 409, 409, 404, 409]
    assert responses[0].json()["reply_status"] == "pending"
    assert responses[0].json()["reply_retried_by"] == TEST_ACTOR
    assert responses[0].json()["reply_retried_at"] is not None
    assert responses[0].json()["id"] == str(failed)
    assert "15 minutes" in responses[2].json()["detail"]
    assert responses[3].json() == {
        "detail": "only a failed or stuck reply can be retried (reply is sent)"
    }
    # The stuck reply's old claim is gone: its late result is refused, and the next claim
    # hands it out again (it may reach the customer twice; that is the trade-off).
    assert (await delivery(pool, stuck))["claim_id"] is None
    assert set(ids(await outbox.claim_replies(pool, uuid4(), 5, demo_mode=False))) == {
        failed,
        stuck,
    }


# --- Stats ------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_stats_count_replies_by_delivery_status(pool: AsyncConnectionPool) -> None:
    await approved_reply(pool)

    async with pool.connection() as conn:
        stats = await collect_stats(conn, days=1)

    assert stats.tickets.by_reply_status.get("pending", 0) >= 1
    assert sum(stats.tickets.by_reply_status.values()) == stats.tickets.total
