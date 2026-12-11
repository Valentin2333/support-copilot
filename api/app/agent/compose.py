"""Replies composed by code. These are the only replies that can be sent without a person.

The model proposes a draft for every ticket, but a draft is model-written text and can
say anything a ticket talked it into. So auto-approval never sends it. For the two safe
cases, this module builds the reply itself from material we control:

- order status: fixed sentences filled with facts from the order (status, carrier,
  tracking link and number, dates), plus the shipping policy chunk it is based on;
- product question: the verbatim text of one retrieved chunk of the product FAQ.

Each composer returns None when it cannot answer from that material alone (a cancelled
or refunded order, a lost or overdue parcel, no FAQ chunk the model also chose...). The ticket then
waits for a person, who sees the model's draft.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from app.agent.order_facts import order_status_sentence
from app.agent.schemas import PolicyHitRecord
from app.orders.models import Order

SHIPPING_POLICY_SLUG = "shipping-and-delivery"
# The product FAQ: every chunk is plain product information, with no money or approval
# language (a test checks this), so its text can be sent as it is.
PRODUCT_FAQ_SLUG = "product-care-and-sizing"
SIGN_OFF = "\n\nWarm regards,\nThe Quillmoss Supply Co. support team"

# Order situations that involve money or a decision, which code must not answer alone.
_FINANCIAL_STATUSES_TO_COMPOSE = frozenset({"paid"})
_SHIPMENT_STATUSES_NOT_TO_COMPOSE = frozenset({"failure"})
# A parcel this many days past its estimated delivery needs a person (an investigation,
# maybe a replacement), not a "running late" template.
OVERDUE_GRACE_DAYS = 2
_REACHED_THE_CUSTOMER = frozenset({"delivered", "attempted_delivery", "ready_for_pickup"})
# A first name from the order is used only if it is a plain name.
# Letters, with single hyphens or apostrophes between them: 'Anne-Marie', "O'Neill".
_PLAIN_NAME = re.compile(r"[^\W\d_](?:['-]?[^\W\d_]){0,29}")


@dataclass(frozen=True)
class ComposedReply:
    text: str
    citations: list[PolicyHitRecord]


def compose_order_status_reply(
    order: Order, policy_hits: Sequence[PolicyHitRecord], today: date
) -> ComposedReply | None:
    """A status reply built from the order's own facts, or None if code should not answer."""
    if order.cancelled_at or order.refunds:
        return None
    if order.financial_status not in _FINANCIAL_STATUSES_TO_COMPOSE:
        return None
    if any(f.shipment_status in _SHIPMENT_STATUSES_NOT_TO_COMPOSE for f in order.fulfillments):
        return None
    if delivery_overdue(order, today):
        return None
    shipping = next((hit for hit in policy_hits if hit["doc_slug"] == SHIPPING_POLICY_SLUG), None)
    if shipping is None:
        return None
    body = f"Thanks for getting in touch. {order_status_sentence(order, today)}"
    return ComposedReply(
        text=f"{greeting(order.customer.first_name)}\n\n{body}{SIGN_OFF}",
        citations=[shipping],
    )


def delivery_overdue(order: Order, today: date) -> bool:
    """True when a shipment still on its way is more than OVERDUE_GRACE_DAYS past its
    estimated delivery date. A parcel that reached the customer's door or pickup point
    (delivered, attempted, ready for pickup) is not overdue, whatever the estimate said."""
    deadline = today - timedelta(days=OVERDUE_GRACE_DAYS)
    return any(
        fulfillment.estimated_delivery_at is not None
        and fulfillment.estimated_delivery_at < deadline
        and fulfillment.shipment_status not in _REACHED_THE_CUSTOMER
        for fulfillment in order.fulfillments
    )


def compose_product_answer(
    policy_hits: Sequence[PolicyHitRecord], cited_chunk_ids: Sequence[str]
) -> ComposedReply | None:
    """The top retrieved chunk, verbatim, if it is a product FAQ answer the model also
    cited. Two independent signals (search rank and the model's choice) must agree that
    it answers the question; otherwise a person picks the answer."""
    if not policy_hits:
        return None
    top = policy_hits[0]
    if top["doc_slug"] != PRODUCT_FAQ_SLUG or top["chunk_id"].endswith("#overview"):
        return None
    if top["chunk_id"] not in cited_chunk_ids:
        return None
    question = top["heading"].split(" > ")[-1]
    body = (
        "Thanks for your question. Here is the answer from our product FAQ "
        f"({question}):\n\n{top['content'].strip()}"
    )
    return ComposedReply(text=f"{greeting(None)}\n\n{body}{SIGN_OFF}", citations=[top])


def greeting(first_name: str | None) -> str:
    """'Hi Emma,' for a plain first name from the order, otherwise 'Hello,'. The ticket's
    sender name is never used: the customer can write anything there."""
    name = (first_name or "").strip()
    return f"Hi {name}," if _PLAIN_NAME.fullmatch(name) else "Hello,"
