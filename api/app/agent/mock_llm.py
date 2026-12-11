"""Deterministic stand-ins for the classify and draft calls in mock mode (`LLM_MOCK=true`).

Classification uses keyword rules; drafts are templates that cite the top retrieved
policy chunk. Same input, same output, no network. They exist to exercise the graph,
the policy gate and the API end to end, not to judge answer quality (the eval suite
does that with a real model).
"""

import re
from collections.abc import Sequence
from datetime import date, datetime

from app.agent.order_facts import order_status_sentence
from app.agent.schemas import Category, DraftReply, PolicyHitRecord, TicketClassification
from app.orders.models import Order

MOCK_SIGNATURE = "\n\nWarm regards,\nThe Quillmoss Supply Co. support team"

_ORDER_NUMBER_RE = re.compile(
    r"(?:#\s?|\border\s+(?:number\s+|no\.?\s*|nr\.?\s*)?#?)(\d{3,10})\b", re.IGNORECASE
)

# Keyword lists per category, checked in this order; the first category wins ties.
_CATEGORY_KEYWORDS: dict[Category, tuple[str, ...]] = {
    "complaint": (
        "unacceptable", "terrible", "awful", "disappointed", "disappointing", "furious",
        "angry", "worst", "complain", "ridiculous", "rude", "never again", "fed up",
    ),
    "refund": (
        "refund", "money back", "reimburse", "chargeback", "price adjustment", "compensation",
        "discount", "store credit", "charged twice",
    ),
    "return": (
        "return", "exchange", "send it back", "send back", "swap", "too big", "too small",
        "doesn't fit", "does not fit",
    ),
    "order_status": (
        "where is", "where's", "tracking", "arrive", "delivery", "delivered",
        "shipped", "package", "parcel", "status", "late", "delayed", "when will",
    ),
    "product_question": (
        "shrink", "wash", "sizing", "size chart", "fit", "material", "dishwasher", "care",
        "restock", "in stock", "made of", "measurements", "linen", "wool", "stoneware",
    ),
}  # fmt: skip
# Complaint and money words say more about the request than words like "package",
# which almost every email about an order contains.
_CATEGORY_WEIGHTS: dict[Category, float] = {
    "complaint": 2.0,
    "refund": 2.0,
    "return": 1.5,
    "order_status": 1.0,
    "product_question": 1.0,
}
# Vague follow-ups: probably about an order, but too thin to act on without a person.
_VAGUE_ORDER_PHRASES = ("any update", "any news", "my stuff", "still waiting")

# Worded with the policies' vocabulary, because the intent is part of the search query.
_INTENTS: dict[Category, str] = {
    "order_status": "Asks for the delivery status and tracking of {order}.",
    "refund": "Asks for a refund (money back) on {order}.",
    "return": "Wants to return or exchange an item from {order}.",
    "product_question": "Asks a product question about care, sizing or materials.",
    "complaint": "Complains about {order} and expects a response from the team.",
    "other": "General enquiry that fits no specific category.",
}


_REQUEST_LABELS: dict[Category, str] = {
    "refund": "Refund request",
    "return": "Return request",
    "complaint": "Complaint",
}


def extract_order_number(text: str) -> str | None:
    match = _ORDER_NUMBER_RE.search(text)
    return match.group(1) if match else None


def mock_classify(subject: str, body: str) -> TicketClassification:
    text = f"{subject}\n{body}".lower()
    hits = {
        category: sum(1 for keyword in keywords if keyword in text)
        for category, keywords in _CATEGORY_KEYWORDS.items()
    }
    order_number = extract_order_number(f"{subject}\n{body}")
    # max() keeps the first of equal scores, so the dict order breaks ties.
    best = max(hits, key=lambda category: hits[category] * _CATEGORY_WEIGHTS[category])
    if hits[best] == 0:
        if any(phrase in text for phrase in _VAGUE_ORDER_PHRASES):
            return _classification("order_status", 0.6, order_number)
        return _classification("other", 0.45, order_number)

    confidence = 0.7 + 0.1 * min(hits[best] - 1, 2)
    if order_number and best != "product_question":
        confidence += 0.1
    competing = sum(1 for category, count in hits.items() if count and category != best)
    confidence -= 0.05 * competing
    return _classification(best, max(0.3, min(confidence, 0.97)), order_number)


def _classification(
    category: Category, confidence: float, order_number: str | None
) -> TicketClassification:
    order = f"order #{order_number}" if order_number else "their order"
    return TicketClassification(
        category=category,
        confidence=round(confidence, 2),
        order_number=order_number,
        intent=_INTENTS[category].format(order=order),
    )


def mock_draft(
    *,
    customer_name: str | None,
    received_at: str,
    category: Category,
    order: Order | None,
    order_number: str | None,
    details_withheld: bool,
    policy_hits: Sequence[PolicyHitRecord],
) -> DraftReply:
    greeting = f"Hi {customer_name.split()[0]}," if customer_name else "Hi there,"
    top_hit = policy_hits[0] if policy_hits else None
    body, summary = _body_and_summary(
        category, order, order_number, details_withheld, top_hit, date_of(received_at)
    )
    return DraftReply(
        reply=f"{greeting}\n\n{body}{MOCK_SIGNATURE}",
        cited_chunk_ids=[top_hit["chunk_id"]] if top_hit else [],
        decision_summary=summary,
    )


def date_of(iso_timestamp: str) -> date:
    return datetime.fromisoformat(iso_timestamp).date()


def _body_and_summary(
    category: Category,
    order: Order | None,
    order_number: str | None,
    details_withheld: bool,
    top_hit: PolicyHitRecord | None,
    today: date,
) -> tuple[str, str]:
    review = (
        "I have passed your message to a member of our support team. They review every "
        "request like this personally and will reply to you by email, usually within two "
        "business days. We can't confirm an outcome before that review."
    )
    if details_withheld:
        # Neutral on purpose: never confirm to a stranger that an order exists.
        return (
            "Thanks for getting in touch. For your privacy, we can only discuss an order "
            "with the email address it was placed with. Please reply from that address and "
            "include your order number.",
            "Sender is not the order's customer; asked them to write from the checkout email.",
        )
    if order_number and order is None:
        return (
            f"Thanks for getting in touch. I couldn't find an order with the number "
            f"#{order_number}. Could you check the number in your order confirmation email "
            "and reply with it?",
            f"Order #{order_number} not found; asked the customer to confirm the number.",
        )
    if category == "order_status" and order is not None:
        return (
            f"Thanks for getting in touch. {order_status_sentence(order, today)}",
            f"Shared the current status of order {order.name}.",
        )
    if category == "order_status":
        return (
            "Thanks for getting in touch. Could you send us your order number (it starts "
            "with # and is in your confirmation email)? Then we can check where it is.",
            "No order identified; asked the customer for the order number.",
        )
    if category == "product_question" and top_hit is not None:
        first_sentence = re.split(r"(?<=[.!?])\s+", top_hit["content"].strip())[0]
        return (
            f"Thanks for your question. {first_sentence} You can find more detail in our "
            f"{top_hit['doc_title']}.",
            f"Answered from '{top_hit['heading']}'.",
        )
    if category in ("refund", "return", "complaint"):
        about = f" about order {order.name}" if order else ""
        return (
            f"Thank you for your message{about}, and I'm sorry for the trouble. {review}",
            f"{_REQUEST_LABELS[category]} acknowledged and passed to staff; no outcome promised.",
        )
    return (
        f"Thank you for your message. {review}",
        "General enquiry acknowledged and passed to staff.",
    )
