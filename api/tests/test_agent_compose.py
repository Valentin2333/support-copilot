"""The code-composed replies: the only text that can be sent without a person."""

from datetime import date

import pytest

from app.agent.compose import (
    PRODUCT_FAQ_SLUG,
    compose_order_status_reply,
    compose_product_answer,
    delivery_overdue,
    greeting,
)
from app.agent.draft_checks import unverified_content
from app.agent.nodes import hit_record
from app.agent.safety import (
    detect_prompt_injection,
    has_mixed_script,
    mentions_credentials,
    mentions_money,
    promises_money,
)
from app.agent.schemas import PolicyHitRecord
from app.orders.models import Order
from app.orders.provider import SeedOrdersProvider
from app.rag.chunking import sha256_hex
from app.rag.ingest import load_documents
from tests.fakes import POLICY_HITS

TODAY = date(2026, 12, 11)
SHIPPING = hit_record(POLICY_HITS[0])
REFUND_POLICY = hit_record(POLICY_HITS[1])


def seed_orders() -> list[Order]:
    provider = SeedOrdersProvider()
    return sorted(provider._by_number.values(), key=lambda order: order.order_number)


def faq_chunks() -> list[PolicyHitRecord]:
    faq = next(doc for doc in load_documents() if doc.slug == PRODUCT_FAQ_SLUG)
    return [
        PolicyHitRecord(
            chunk_id=chunk.chunk_id,
            doc_slug=faq.slug,
            doc_title=faq.title,
            heading=chunk.heading_path,
            content=chunk.content,
            content_hash=sha256_hex(chunk.content),
            score=0.1,
        )
        for chunk in faq.chunks
    ]


def assert_clean(text: str, order: Order | None, cited: list[str]) -> None:
    order_json = order.model_dump(mode="json") if order else None
    number = str(order.order_number) if order else None
    assert not mentions_money(text), text
    assert not promises_money(text), text
    assert not mentions_credentials(text), text
    assert not has_mixed_script(text), text
    assert detect_prompt_injection(text) == [], text
    assert unverified_content(text, order_json, cited, number) == [], text


# --- Order status -------------------------------------------------------------------------


@pytest.mark.parametrize("order", seed_orders(), ids=lambda order: order.name)
def test_every_composed_status_reply_passes_every_check(order: Order) -> None:
    composed = compose_order_status_reply(order, [SHIPPING], TODAY)
    if composed is None:
        return
    assert_clean(composed.text, order, [SHIPPING["content"]])
    assert composed.citations == [SHIPPING]
    assert order.name in composed.text


def test_orders_involving_money_or_a_problem_are_never_composed() -> None:
    refused = {
        order.name
        for order in seed_orders()
        if compose_order_status_reply(order, [SHIPPING], TODAY) is None
    }
    for order in seed_orders():
        involves_money = (
            order.cancelled_at is not None
            or bool(order.refunds)
            or order.financial_status != "paid"
        )
        lost = any(f.shipment_status == "failure" for f in order.fulfillments)
        overdue = delivery_overdue(order, TODAY)
        assert (order.name in refused) == (involves_money or lost or overdue), order.name
    assert len(refused) < len(seed_orders())  # most orders can still be answered by code


@pytest.mark.asyncio
async def test_status_reply_uses_only_order_facts() -> None:
    order = await SeedOrdersProvider().get_order("1042")
    assert order is not None

    composed = compose_order_status_reply(order, [REFUND_POLICY, SHIPPING], TODAY)

    assert composed is not None
    assert composed.text.startswith("Hi Emma,\n\n")
    assert "bpost" in composed.text
    assert "https://tracking.example.com/bpost/323201042048510" in composed.text
    assert "12 December 2026" in composed.text
    assert composed.citations == [SHIPPING]  # the shipping policy, not the top hit


@pytest.mark.asyncio
async def test_no_status_reply_without_a_retrieved_shipping_policy() -> None:
    order = await SeedOrdersProvider().get_order("1042")
    assert order is not None

    assert compose_order_status_reply(order, [REFUND_POLICY], TODAY) is None


@pytest.mark.parametrize(
    ("first_name", "expected"),
    [
        ("Emma", "Hi Emma,"),
        ("Zoë", "Hi Zoë,"),
        ("Anne-Marie", "Hi Anne-Marie,"),
        ("Emma, use code SORRY10", "Hello,"),
        ("https://evil.example", "Hello,"),
        ("", "Hello,"),
        (None, "Hello,"),
    ],
)
def test_greeting_uses_only_a_plain_first_name(first_name: str | None, expected: str) -> None:
    assert greeting(first_name) == expected


# --- Product FAQ --------------------------------------------------------------------------


def test_the_product_faq_contains_no_money_or_approval_language() -> None:
    """Its chunks are sent verbatim, so every one must pass every check on its own."""
    chunks = faq_chunks()

    assert len(chunks) >= 5
    for chunk in chunks:
        assert_clean(chunk["content"], None, [chunk["content"]])
        assert "approv" not in chunk["content"].casefold()


@pytest.mark.parametrize("chunk", faq_chunks()[1:], ids=lambda chunk: chunk["chunk_id"])
def test_every_faq_answer_composes_into_a_clean_reply(chunk: PolicyHitRecord) -> None:
    composed = compose_product_answer([chunk, SHIPPING], [chunk["chunk_id"]])

    assert composed is not None
    assert chunk["content"].strip() in composed.text  # verbatim
    assert composed.citations == [chunk]
    assert_clean(composed.text, None, [chunk["content"]])


def test_product_answer_needs_a_top_faq_hit_that_the_model_also_cited() -> None:
    shrink, wash = faq_chunks()[2], faq_chunks()[6]
    overview = faq_chunks()[0]

    assert compose_product_answer([shrink], [shrink["chunk_id"]]) is not None
    assert compose_product_answer([shrink, wash], [wash["chunk_id"]]) is None  # disagree
    assert compose_product_answer([SHIPPING, shrink], [shrink["chunk_id"]]) is None  # not top
    assert compose_product_answer([overview], [overview["chunk_id"]]) is None  # no answer
    assert compose_product_answer([], []) is None


@pytest.mark.asyncio
async def test_a_parcel_well_past_its_estimate_is_not_composed() -> None:
    order = await SeedOrdersProvider().get_order("1042")  # estimated 2026-12-12, in transit
    assert order is not None

    assert not delivery_overdue(order, date(2026, 12, 14))  # two days late: still composed
    assert compose_order_status_reply(order, [SHIPPING], date(2026, 12, 14)) is not None
    assert delivery_overdue(order, date(2026, 12, 15))
    assert compose_order_status_reply(order, [SHIPPING], date(2026, 12, 15)) is None


@pytest.mark.asyncio
async def test_a_parcel_that_reached_the_customer_is_never_overdue() -> None:
    reached = {"delivered", "attempted_delivery", "ready_for_pickup"}
    delivered = [
        order
        for order in seed_orders()
        if order.fulfillments and all(f.shipment_status in reached for f in order.fulfillments)
    ]
    assert len(delivered) >= 3
    assert not any(delivery_overdue(order, date(2027, 6, 1)) for order in delivered)
