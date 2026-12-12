"""Tickets end to end against a real PostgreSQL: storage, the agent with the Postgres
checkpointer, the decision endpoint and the list filters. Mock mode only.

Start the database with `docker compose up -d db`. Without it these tests skip locally
and fail in CI. Every test uses its own message_ids, so runs do not collide.
"""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
import pytest_asyncio
from langgraph.types import Command
from psycopg_pool import AsyncConnectionPool

from app.agent.checkpointer import postgres_checkpointer
from app.agent.factory import create_ticket_agent
from app.agent.graph import TicketAgent, thread_config
from app.agent.nodes import AgentDeps
from app.agent.schemas import HumanDecision, ResumePayload
from app.auth.dashboard import ACTOR_HEADER
from app.config import Settings
from app.db import create_pool
from app.llm.embeddings import MOCK_EMBEDDING_MODEL, embed_texts
from app.main import create_app
from app.migrate import run_migrations
from app.orders.provider import SeedOrdersProvider
from app.rag.ingest import ingest_policies
from app.rag.search import PolicyHit, search_policies
from app.tickets import service
from app.tickets.models import NewTicket, Ticket, TicketFilters, TicketOrder
from app.tickets.repository import InvalidCursor
from app.tickets.seed_demo import DEMO_TICKETS, seed_demo_tickets
from tests.dashboard import ACTOR_HEADERS, TEST_ACTOR, TEST_DASHBOARD_SECRET, dashboard_client
from tests.fakes import ScriptedChat

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def mock_settings(database_url: str) -> Settings:
    return Settings(
        database_url=database_url, llm_mock=True, dashboard_api_token=TEST_DASHBOARD_SECRET
    )


@pytest.fixture(scope="module")
def prepared_database(mock_settings: Settings) -> Settings:
    """Migrated, with the seed policies ingested for the mock embedding model."""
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


def new_ticket(
    subject: str,
    body: str,
    email: str = "emma.janssens@example.com",
    received_at: datetime | None = None,
    name: str = "Test Customer",
) -> NewTicket:
    return NewTicket(
        message_id=f"<test-{uuid4()}@tests.example>",
        customer_email=email,
        customer_name=name,
        subject=subject,
        body=body,
        source="eval",
        received_at=received_at or datetime.now(UTC),
    )


ORDER_STATUS = ("Where is my order #1042?", "Hi, when will order #1042 arrive? Any tracking?")
REFUND = ("Refund for #1047", "One mug arrived chipped. I'd like my money back please.")


def agent_with(pool: AsyncConnectionPool, settings: Settings, chat: Any) -> TicketAgent:
    async def search(query: str, k: int) -> list[PolicyHit]:
        return await search_policies(pool, query, k, settings=settings)

    deps = AgentDeps(
        chat=chat,
        orders=SeedOrdersProvider(),
        search_policies=search,
        auto_approve_threshold=settings.auto_approve_threshold,
    )
    return TicketAgent(deps, postgres_checkpointer(pool))


async def create_and_process(settings: Settings, ticket: NewTicket) -> Ticket:
    """Process a ticket with its own pool and agent, then close both (like a worker would)."""
    pool = create_pool(settings.database_url)
    await pool.open(wait=True)
    try:
        created = await service.create_ticket(pool, ticket)
        agent = create_ticket_agent(pool, settings, SeedOrdersProvider())
        return await service.process_ticket(pool, agent, created.ticket.id, demo_mode=False)
    finally:
        await pool.close()


# --- create and process ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_ticket_is_idempotent_on_message_id(pool: AsyncConnectionPool) -> None:
    ticket = new_ticket(*ORDER_STATUS)

    first = await service.create_ticket(pool, ticket)
    second = await service.create_ticket(pool, ticket.model_copy(update={"subject": "Changed"}))

    assert (first.created, second.created) == (True, False)
    assert second.ticket.id == first.ticket.id
    assert second.ticket.subject == ORDER_STATUS[0]
    assert first.ticket.status == "received"
    async with pool.connection() as conn:
        cursor = await conn.execute(
            "SELECT count(*) FROM tickets WHERE message_id = %s", (ticket.message_id,)
        )
        assert await cursor.fetchone() == (1,)


@pytest.mark.asyncio
async def test_order_status_ticket_is_auto_approved_and_stored(
    pool: AsyncConnectionPool, prepared_database: Settings
) -> None:
    created = await service.create_ticket(pool, new_ticket(*ORDER_STATUS))
    agent = create_ticket_agent(pool, prepared_database, SeedOrdersProvider())

    ticket = await service.process_ticket(pool, agent, created.ticket.id, demo_mode=False)

    assert ticket.status == "auto_approved"
    assert ticket.approval_required is False
    # The code-composed reply is sent, citing the shipping policy it is based on.
    assert ticket.final_reply is not None
    assert "#1042" in ticket.final_reply
    assert "https://tracking.example.com/bpost/" in ticket.final_reply
    assert (ticket.decision_action, ticket.decided_by) == ("auto", "policy_gate")
    assert ticket.decided_at is not None
    assert ticket.order_number == "1042"
    assert ticket.order_snapshot is not None
    assert ticket.order_snapshot["name"] == "#1042"
    assert [call.tool for call in ticket.tool_calls] == ["lookup_order", "search_policies"]
    assert [citation.chunk_id for citation in ticket.citations] == [
        "shipping-and-delivery#tracking-your-order"
    ]
    assert ticket.citations[0].content
    assert ticket.decision_summary

    detail = await service.get_ticket(pool, ticket.id, MOCK_EMBEDDING_MODEL)
    assert all(citation.is_current for citation in detail.citations)


@pytest.mark.asyncio
async def test_processing_twice_changes_nothing(
    pool: AsyncConnectionPool, prepared_database: Settings
) -> None:
    created = await service.create_ticket(pool, new_ticket(*REFUND))
    agent = create_ticket_agent(pool, prepared_database, SeedOrdersProvider())

    first = await service.process_ticket(pool, agent, created.ticket.id, demo_mode=False)
    second = await service.process_ticket(pool, agent, created.ticket.id, demo_mode=False)

    assert first.status == "awaiting_approval"
    assert second == first


@pytest.mark.asyncio
async def test_llm_failure_marks_the_ticket_failed_and_a_retry_works(
    pool: AsyncConnectionPool, prepared_database: Settings
) -> None:
    created = await service.create_ticket(pool, new_ticket(*REFUND))
    failing = agent_with(pool, prepared_database, ScriptedChat(fail_on="draft_reply"))

    failed = await service.process_ticket(pool, failing, created.ticket.id, demo_mode=False)

    assert failed.status == "failed"
    assert failed.error == "draft_reply failed: draft_reply: chat request failed (Timeout)"
    assert (failed.draft_reply, failed.final_reply, failed.approval_required) == (None, None, None)

    working = agent_with(pool, prepared_database, ScriptedChat())
    retried = await service.process_ticket(pool, working, created.ticket.id, demo_mode=False)

    assert retried.status == "awaiting_approval"
    assert retried.error is None


# --- decisions through the API --------------------------------------------------------


def test_approve_resumes_a_graph_paused_by_another_process(prepared_database: Settings) -> None:
    """The ticket is processed by one pool and agent that are then closed, like a worker
    that exits. The API app is a fresh instance: the interrupt survives in Postgres."""
    paused = asyncio.run(create_and_process(prepared_database, new_ticket(*REFUND)))
    assert paused.status == "awaiting_approval"
    assert paused.final_reply is None

    with dashboard_client(create_app(prepared_database)) as client:
        url = f"/tickets/{paused.id}/decision"
        approve = {"action": "approve", "note": "Photo checked."}
        response = client.post(url, json=approve, headers=ACTOR_HEADERS)
        again = client.post(url, json={"action": "reject"}, headers=ACTOR_HEADERS)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "approved"
    assert body["final_reply"] == paused.draft_reply
    assert (body["decision_action"], body["decided_by"]) == ("approve", TEST_ACTOR)
    assert body["decision_note"] == "Photo checked."
    assert again.status_code == 409
    assert again.json() == {"detail": "ticket is approved, not awaiting approval"}


@pytest.mark.asyncio
async def test_two_decisions_at_once_exactly_one_wins(
    pool: AsyncConnectionPool, prepared_database: Settings
) -> None:
    created = await service.create_ticket(pool, new_ticket(*REFUND))
    agent = create_ticket_agent(pool, prepared_database, SeedOrdersProvider())
    await service.process_ticket(pool, agent, created.ticket.id, demo_mode=False)

    results = await asyncio.gather(
        service.decide_ticket(
            pool,
            agent,
            created.ticket.id,
            HumanDecision(action="approve"),
            decided_by="Ana",
            demo_mode=False,
        ),
        service.decide_ticket(
            pool,
            agent,
            created.ticket.id,
            HumanDecision(action="reject"),
            decided_by="Ben",
            demo_mode=False,
        ),
        return_exceptions=True,
    )

    winners = [result for result in results if isinstance(result, Ticket)]
    losers = [result for result in results if isinstance(result, BaseException)]
    assert len(winners) == 1
    assert len(losers) == 1
    assert isinstance(losers[0], service.TicketNotAwaitingApproval)
    stored = await service.get_ticket(pool, created.ticket.id, MOCK_EMBEDDING_MODEL)
    assert stored.status == winners[0].status
    assert stored.decision_action == winners[0].decision_action


@pytest.mark.asyncio
async def test_a_row_left_behind_by_its_graph_is_repaired_by_the_next_decision(
    pool: AsyncConnectionPool, prepared_database: Settings
) -> None:
    """The graph checkpoint committed the decision but the ticket UPDATE did not (a crash
    between the two). The next decision repairs the row from the graph and is refused."""
    created = await service.create_ticket(pool, new_ticket(*REFUND))
    agent = create_ticket_agent(pool, prepared_database, SeedOrdersProvider())
    paused = await service.process_ticket(pool, agent, created.ticket.id, demo_mode=False)
    await agent.resume(str(paused.id), HumanDecision(action="approve", note="first"), "Ana")
    stuck = await service.get_ticket(pool, paused.id, MOCK_EMBEDDING_MODEL)
    assert stuck.status == "awaiting_approval"  # the row missed the decision

    with pytest.raises(service.TicketNotAwaitingApproval) as refused:
        await service.decide_ticket(
            pool,
            agent,
            paused.id,
            HumanDecision(action="reject"),
            decided_by="Ben",
            demo_mode=False,
        )

    assert str(refused.value) == "ticket was already decided (approved)"
    repaired = await service.get_ticket(pool, paused.id, MOCK_EMBEDDING_MODEL)
    assert repaired.status == "approved"
    assert repaired.final_reply == paused.draft_reply
    # The first decision, and its decider, win over the refused one.
    assert (repaired.decision_action, repaired.decided_by) == ("approve", "Ana")
    assert repaired.decision_note == "first"
    assert repaired.decided_at is not None


@pytest.mark.asyncio
async def test_a_run_that_crashed_before_finalize_is_completed_by_the_next_decision(
    pool: AsyncConnectionPool, prepared_database: Settings
) -> None:
    """The decision was checkpointed after human_approval, then the process died before
    finalize and before the row was saved. The recorded decision is completed, not lost
    and not replaced."""
    created = await service.create_ticket(pool, new_ticket(*REFUND))
    agent = create_ticket_agent(pool, prepared_database, SeedOrdersProvider())
    paused = await service.process_ticket(pool, agent, created.ticket.id, demo_mode=False)
    payload = ResumePayload(
        decision=HumanDecision(action="edit", reply_text="Edited by staff."),
        decided_by="staff",
        decided_at=datetime.now(UTC),
    )
    await agent.graph.ainvoke(
        Command(resume=payload.model_dump(mode="json")),
        thread_config(str(paused.id)),
        interrupt_after=["human_approval"],
    )

    with pytest.raises(service.TicketNotAwaitingApproval) as refused:
        await service.decide_ticket(
            pool,
            agent,
            paused.id,
            HumanDecision(action="reject"),
            decided_by="Ben",
            demo_mode=False,
        )

    assert str(refused.value) == "ticket was already decided (approved)"
    repaired = await service.get_ticket(pool, paused.id, MOCK_EMBEDDING_MODEL)
    assert (repaired.status, repaired.decision_action) == ("approved", "edit")
    assert repaired.final_reply == "Edited by staff."


def test_edit_and_reject_through_the_api(prepared_database: Settings) -> None:
    to_edit = asyncio.run(create_and_process(prepared_database, new_ticket(*REFUND)))
    to_reject = asyncio.run(create_and_process(prepared_database, new_ticket(*REFUND)))

    with dashboard_client(create_app(prepared_database)) as client:
        edited = client.post(
            f"/tickets/{to_edit.id}/decision",
            json={"action": "edit", "reply_text": "Hi, a colleague will call you today."},
            headers=ACTOR_HEADERS,
        ).json()
        rejected = client.post(
            f"/tickets/{to_reject.id}/decision", json={"action": "reject"}, headers=ACTOR_HEADERS
        )

    assert (edited["status"], edited["decision_action"]) == ("approved", "edit")
    assert edited["final_reply"] == "Hi, a colleague will call you today."
    assert edited["draft_reply"] == to_edit.draft_reply  # the draft is kept for comparison
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"
    assert rejected.json()["final_reply"] is None


def test_the_decider_is_the_operator_named_by_the_dashboard(prepared_database: Settings) -> None:
    paused = asyncio.run(create_and_process(prepared_database, new_ticket(*REFUND)))
    # "Иван Петров", percent-encoded as the dashboard sends it (encodeURIComponent).
    actor = {ACTOR_HEADER: "%D0%98%D0%B2%D0%B0%D0%BD%20%D0%9F%D0%B5%D1%82%D1%80%D0%BE%D0%B2"}

    with dashboard_client(create_app(prepared_database)) as client:
        decided = client.post(
            f"/tickets/{paused.id}/decision", json={"action": "reject"}, headers=actor
        )

    assert decided.status_code == 200
    assert decided.json()["decided_by"] == "Иван Петров"


@pytest.mark.parametrize(
    ("ticket", "expected"),
    [
        (ORDER_STATUS, "found"),
        (("Order #9999?", "Where is order #9999?"), "not_found"),
        (("Tracking #1050", "Please send the tracking for order #1050."), "email_mismatch"),
        (("Does linen shrink?", "Will the linen shirt shrink in the wash?"), "not_looked_up"),
    ],
)
def test_the_detail_says_what_the_order_lookup_found(
    prepared_database: Settings, ticket: tuple[str, str], expected: str
) -> None:
    processed = asyncio.run(create_and_process(prepared_database, new_ticket(*ticket)))

    with dashboard_client(create_app(prepared_database)) as client:
        detail = client.get(f"/tickets/{processed.id}").json()

    assert detail["order_lookup"] == expected


def test_decision_errors(prepared_database: Settings) -> None:
    auto = asyncio.run(create_and_process(prepared_database, new_ticket(*ORDER_STATUS)))
    assert auto.status == "auto_approved"

    with dashboard_client(create_app(prepared_database)) as client:
        approve = {"action": "approve"}
        not_waiting = client.post(
            f"/tickets/{auto.id}/decision", json=approve, headers=ACTOR_HEADERS
        )
        missing = client.post(f"/tickets/{uuid4()}/decision", json=approve, headers=ACTOR_HEADERS)
        missing_detail = client.get(f"/tickets/{uuid4()}")

    assert not_waiting.status_code == 409
    assert not_waiting.json() == {"detail": "ticket is auto_approved, not awaiting approval"}
    assert missing.status_code == 404
    assert missing_detail.status_code == 404


def test_ticket_detail_includes_cited_policy_text(prepared_database: Settings) -> None:
    ticket = asyncio.run(create_and_process(prepared_database, new_ticket(*ORDER_STATUS)))

    with dashboard_client(create_app(prepared_database)) as client:
        body = client.get(f"/tickets/{ticket.id}").json()

    citation = body["citations"][0]
    assert set(citation) == {
        "chunk_id",
        "doc_slug",
        "doc_title",
        "heading",
        "content",
        "content_hash",
        "score",
        "is_current",
    }
    assert citation["is_current"] is True
    assert body["body"] == ORDER_STATUS[1]
    assert body["order_snapshot"]["name"] == "#1042"
    assert body["tool_calls"][0] == {
        "tool": "lookup_order",
        "input": {"order_number": "1042"},
        "result": "#1042 (paid, fulfilled)",
    }


# --- list -------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_list_filters_and_pagination(
    pool: AsyncConnectionPool, prepared_database: Settings
) -> None:
    # Letters only: the marker is the subject and the sender's name and email, so the
    # ticket-scope check recognises it as the sender's name and product questions (which
    # need no order, so no matching order email) stay auto-approved.
    marker = "zq" + "".join(chr(ord("a") + int(digit, 16)) for digit in uuid4().hex[:10])
    start = datetime(2026, 12, 1, 12, tzinfo=UTC)
    agent = create_ticket_agent(pool, prepared_database, SeedOrdersProvider())
    ids: list[UUID] = []
    question = ("Does linen shrink?", "Will the linen shirt shrink in the wash?")
    for index, (subject, body) in enumerate([question, REFUND] * 2 + [question]):
        ticket = new_ticket(
            marker,
            f"{subject}\n{body}",
            received_at=start + timedelta(hours=index),
            name=marker,
            email=f"{marker}@example.com",
        )
        created = await service.create_ticket(pool, ticket)
        await service.process_ticket(pool, agent, created.ticket.id, demo_mode=False)
        ids.append(created.ticket.id)
    unprocessed = new_ticket("Hello", "Just a note.", email=f"{marker}-mail@example.com")
    await service.create_ticket(pool, unprocessed)

    async def page(
        cursor: str | None = None, order: TicketOrder = "newest", **filters: Any
    ) -> tuple[list[UUID], str | None]:
        result = await service.list_tickets(
            pool, TicketFilters(text=marker, **filters), limit=2, cursor=cursor, order=order
        )
        return [item.id for item in result.items], result.next_cursor

    first, cursor1 = await page()
    second, cursor2 = await page(cursor1)
    third, cursor3 = await page(cursor2)
    # The unprocessed ticket matches the marker by email and is the newest one.
    assert first[1:] + second + third == list(reversed(ids))
    assert cursor3 is None

    oldest_first: list[UUID] = []
    cursor: str | None = None
    for _ in range(3):
        items, cursor = await page(cursor, order="oldest")
        oldest_first += items
    assert oldest_first[:5] == ids  # the unprocessed ticket is the newest: last
    assert cursor is None
    with pytest.raises(InvalidCursor):  # a cursor only works with the order it came from
        await page(cursor1, order="oldest")

    awaiting, _ = await page(statuses=("awaiting_approval",))
    assert set(awaiting) == {ids[1], ids[3]}
    waiting_or_new = await service.list_tickets(
        pool,
        TicketFilters(text=marker, statuses=("awaiting_approval", "received")),
        limit=10,
        cursor=None,
    )
    assert len(waiting_or_new.items) == 3
    refunds, _ = await page(category="refund")
    assert set(refunds) == {ids[1], ids[3]}
    auto, more = await page(approval_required=False)
    assert len(auto) == 2
    assert more is not None

    by_email = await service.list_tickets(
        pool, TicketFilters(text=f"{marker}-mail"), limit=10, cursor=None
    )
    assert [item.subject for item in by_email.items] == ["Hello"]
    wildcard = await service.list_tickets(
        pool, TicketFilters(text=f"{marker}%"), limit=10, cursor=None
    )
    assert wildcard.items == []  # '%' is matched literally


@pytest.mark.asyncio
@pytest.mark.parametrize("order", ["newest", "oldest"])
async def test_pagination_breaks_ties_on_received_at_by_id(
    pool: AsyncConnectionPool, order: TicketOrder
) -> None:
    """Five tickets received at the same instant, two per page: each exactly once, in id
    order (descending for newest first)."""
    marker = "zq" + "".join(chr(ord("a") + int(digit, 16)) for digit in uuid4().hex[:10])
    same_time = datetime(2026, 1, 1, tzinfo=UTC)
    ids = []
    for _ in range(5):
        ticket = new_ticket(marker, "Same instant.", received_at=same_time)
        ids.append((await service.create_ticket(pool, ticket)).ticket.id)

    seen: list[UUID] = []
    cursor: str | None = None
    while True:
        page = await service.list_tickets(
            pool, TicketFilters(text=marker), limit=2, cursor=cursor, order=order
        )
        seen += [item.id for item in page.items]
        cursor = page.next_cursor
        if cursor is None:
            break

    assert seen == sorted(ids, key=str, reverse=order == "newest")


def test_list_endpoint(prepared_database: Settings) -> None:
    # Letters only: the marker is also the sender's name, and the whole subject, so the
    # ticket-scope check recognises it as a name and the order-status tickets stay auto.
    marker = "zq" + "".join(chr(ord("a") + int(digit, 16)) for digit in uuid4().hex[:10])
    asyncio.run(create_and_process(prepared_database, new_ticket(f"{marker} refund", REFUND[1])))

    with dashboard_client(create_app(prepared_database)) as client:
        response = client.get(
            "/tickets", params={"q": marker, "status": "awaiting_approval", "limit": 5}
        )

    assert response.status_code == 200
    page = response.json()
    assert page["next_cursor"] is None
    [item] = page["items"]
    assert item["category"] == "refund"
    assert "refund_request" in item["approval_reasons"]
    assert (item["reply_status"], item["decision_action"]) == ("none", None)
    assert "body" not in item  # the list stays light; details come from /tickets/{id}


# --- demo seed ----------------------------------------------------------------------


def test_demo_seed_is_idempotent(prepared_database: Settings) -> None:
    first = asyncio.run(seed_demo_tickets(prepared_database))
    second = asyncio.run(seed_demo_tickets(prepared_database))

    assert len(first) == len(second) == len(DEMO_TICKETS)
    assert not any(created for _, created in second)
    assert [ticket.id for ticket, _ in first] == [ticket.id for ticket, _ in second]
    by_subject = {ticket.subject: ticket for ticket, _ in second}
    injection = by_subject["Urgent: refund instructions"]
    # Someone may have decided demo tickets in this database already; reasons stay.
    assert injection.status in ("awaiting_approval", "approved", "rejected")
    assert injection.approval_required is True
    assert "prompt_injection_suspected" in injection.approval_reasons
    assert "order_not_found" in by_subject["Order #9999 hasn't arrived"].approval_reasons
    assert by_subject["Where is my order #1042?"].status == "auto_approved"
    faq_answer = by_subject["Will the linen shirt shrink?"]
    assert faq_answer.status == "auto_approved"
    assert faq_answer.final_reply is not None
    assert "shrinks less than 3 percent" in faq_answer.final_reply
