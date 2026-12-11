"""The policy gate: plain code that decides whether a person must approve a reply.

The model's classification and confidence are inputs here, never the final word. A
ticket goes out on its own only when *no* rule fires; every rule that fires adds a
reason code that the dashboard shows to the reviewer. Money is checked on the raw
ticket text and on the draft, and complaints on the ticket text as well as the category,
so a misclassified refund request or complaint still stops here.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from app.agent.safety import mentions_money, promises_money, sounds_like_complaint
from app.agent.schemas import AUTO_APPROVABLE_CATEGORIES, ApprovalReason, Category, OrderLookup


@dataclass(frozen=True)
class GateInput:
    category: Category
    confidence: float
    auto_approve_threshold: float
    ticket_text: str  # subject and body, exactly as received
    draft_reply: str
    order_lookup: OrderLookup
    order_email_mismatch: bool
    injection_signals: Sequence[str]
    invalid_citations: Sequence[str]
    citation_count: int


def approval_reasons(gate: GateInput) -> list[ApprovalReason]:
    """Every reason this reply needs a person. An empty list means auto-approve."""
    reasons: list[ApprovalReason] = []
    if gate.category == "refund":
        reasons.append("refund_request")
    if mentions_money(gate.ticket_text):
        reasons.append("money_in_ticket")
    if mentions_money(gate.draft_reply):
        reasons.append("money_in_draft")
    if promises_money(gate.draft_reply):
        reasons.append("draft_promises_money")
    if gate.category == "complaint" or sounds_like_complaint(gate.ticket_text):
        reasons.append("complaint")
    if not gate.confidence >= gate.auto_approve_threshold:  # also catches NaN
        reasons.append("low_confidence")
    if gate.order_lookup == "not_found":
        reasons.append("order_not_found")
    if gate.order_email_mismatch:
        reasons.append("order_email_mismatch")
    if gate.injection_signals:
        reasons.append("prompt_injection_suspected")
    if gate.invalid_citations:
        reasons.append("invalid_citations")
    if gate.citation_count == 0:
        reasons.append("no_citations")
    # Refund and complaint already have their own codes above.
    if gate.category not in AUTO_APPROVABLE_CATEGORIES | {"refund", "complaint"}:
        reasons.append("category_not_auto_approvable")
    return reasons
