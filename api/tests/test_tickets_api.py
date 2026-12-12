"""Ticket endpoint validation and helpers that need no database.

Requests here are rejected before any database work, so the app runs without its
lifespan (no pool, no agent).
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.agent.schemas import (
    FIND_ORDERS_TOOL,
    LOOKUP_ORDER_TOOL,
    NO_ORDERS_RESULT,
    ORDER_NOT_FOUND_RESULT,
    ApprovalReason,
    HumanDecision,
)
from app.config import Settings
from app.main import create_app
from app.tickets.models import NewTicket, TicketStatus, ToolCall, order_lookup_result
from app.tickets.repository import InvalidCursor, decode_cursor, encode_cursor, escape_like
from tests.dashboard import ACTOR_HEADERS, TEST_DASHBOARD_SECRET, dashboard_client

UNREACHABLE_DATABASE_URL = "postgresql://nobody:nothing@127.0.0.1:1/nowhere"


@pytest.fixture
def client() -> TestClient:
    settings = Settings(
        database_url=UNREACHABLE_DATABASE_URL,
        llm_mock=True,
        dashboard_api_token=TEST_DASHBOARD_SECRET,
    )
    app = create_app(settings)
    app.state.pool = None  # lifespan not started: any database access would fail loudly
    return dashboard_client(app)


@pytest.mark.parametrize(
    "body",
    [
        {"action": "edit"},
        {"action": "edit", "reply_text": "   "},
        {"action": "approve", "reply_text": "Not allowed with approve"},
        {"action": "reject", "reply_text": "Not allowed with reject"},
        {"action": "refund"},
        {},
        {"action": "approve", "decided_by": "someone"},
        {"action": "approve", "note": "x" * 2001},
    ],
)
def test_invalid_decisions_are_rejected(client: TestClient, body: dict[str, str]) -> None:
    response = client.post(f"/tickets/{uuid4()}/decision", json=body, headers=ACTOR_HEADERS)

    assert response.status_code == 422


def test_decision_needs_a_valid_ticket_id(client: TestClient) -> None:
    response = client.post(
        "/tickets/not-a-uuid/decision", json={"action": "approve"}, headers=ACTOR_HEADERS
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    "params",
    [
        {"limit": "0"},
        {"limit": "101"},
        {"status": "pending"},
        {"category": "teapot"},
        {"approval_required": "maybe"},
        {"q": "x" * 201},
        {"cursor": "not-a-cursor"},
        {"order": "sideways"},
        {"status": ["received", "teapot"]},
    ],
)
def test_invalid_list_parameters_are_rejected(client: TestClient, params: dict[str, str]) -> None:
    response = client.get("/tickets", params=params)

    assert response.status_code == 422


def test_ticket_detail_needs_a_uuid(client: TestClient) -> None:
    assert client.get("/tickets/123").status_code == 422


def test_there_is_no_public_create_endpoint(client: TestClient) -> None:
    response = client.post("/tickets", json={})

    assert response.status_code == 405


def test_valid_decisions() -> None:
    assert HumanDecision(action="approve").reply_text is None
    assert HumanDecision(action="edit", reply_text="New text").reply_text == "New text"
    assert HumanDecision(action="reject", note="Duplicate").note == "Duplicate"


def test_cursor_round_trip_and_garbage() -> None:
    at = datetime(2026, 12, 11, 9, 30, tzinfo=UTC)
    ticket_id = UUID("8c0f6f4e-4f7a-4d36-9f55-2f0a5f0f9b0e")

    assert decode_cursor(encode_cursor(at, ticket_id)) == (at, ticket_id)
    oldest = encode_cursor(at, ticket_id, "oldest")
    assert decode_cursor(oldest, "oldest") == (at, ticket_id)
    with pytest.raises(InvalidCursor):  # a cursor only works with the order it came from
        decode_cursor(oldest, "newest")
    with pytest.raises(InvalidCursor):
        decode_cursor(encode_cursor(at, ticket_id), "oldest")
    for garbage in ["", "!!!", "W10", "WyJ4IiwgInkiXQ"]:  # "", junk, [], ["x", "y"]
        with pytest.raises(InvalidCursor):
            decode_cursor(garbage)


def test_like_wildcards_are_escaped() -> None:
    assert escape_like(r"50%_off\now") == r"50\%\_off\\now"


def test_new_ticket_validation() -> None:
    valid = {
        "message_id": "<abc@example.com>",
        "customer_email": "a@example.com",
        "subject": "Hi",
        "body": "Hello",
        "source": "n8n",
    }
    assert NewTicket.model_validate(valid).received_at.tzinfo is not None
    for change in [
        {"customer_email": "nope"},
        {"source": "email"},
        {"body": "   "},
        {"message_id": ""},
        {"received_at": "2026-12-11T09:00:00"},  # no timezone
    ]:
        with pytest.raises(ValidationError):
            NewTicket.model_validate({**valid, **change})


def lookup(tool: str, result: str) -> ToolCall:
    return ToolCall(tool=tool, input={}, result=result)


@pytest.mark.parametrize(
    ("status", "calls", "reasons", "expected"),
    [
        ("received", [], [], None),
        ("processing", [], [], None),
        ("auto_approved", [lookup(LOOKUP_ORDER_TOOL, "#1042: paid, fulfilled")], [], "found"),
        (
            "awaiting_approval",
            [lookup(LOOKUP_ORDER_TOOL, ORDER_NOT_FOUND_RESULT)],
            ["order_not_found"],
            "not_found",
        ),
        (
            "awaiting_approval",
            [lookup(LOOKUP_ORDER_TOOL, "#1050: paid")],
            ["order_email_mismatch"],
            "email_mismatch",
        ),
        ("auto_approved", [lookup(FIND_ORDERS_TOOL, "1 order(s)")], [], "found_by_email"),
        ("awaiting_approval", [lookup(FIND_ORDERS_TOOL, NO_ORDERS_RESULT)], [], "none_for_email"),
        ("auto_approved", [lookup("search_policies", "3 chunks")], [], "not_looked_up"),
        ("failed", [], [], None),
    ],
)
def test_order_lookup_result(
    status: TicketStatus,
    calls: list[ToolCall],
    reasons: list[ApprovalReason],
    expected: str | None,
) -> None:
    assert order_lookup_result(status, calls, reasons) == expected
