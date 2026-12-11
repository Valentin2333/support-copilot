"""The policy gate: plain code that decides whether a person must approve a reply.

Auto-approval is an allow-list. A reply goes out on its own only if *every* condition
below holds; each one that fails adds a reason code the dashboard shows to the reviewer:

1. the category is one of the safe ones (order_status, product_question);
2. the model's confidence is at least AUTO_APPROVE_THRESHOLD;
3. the ticket looks like English (the keyword checks below are tuned for it);
4. neither the ticket nor the draft mentions money (refunds, credits, discounts, free
   replacements, fees, amounts...) or a promise of money, and the ticket has no strong
   complaint language;
5. the draft's links, contact details and numbers all come from the order or the cited
   policies;
6. the order lookup found nothing suspicious (unknown number, another customer's order);
7. no prompt-injection phrasing, and the draft cites retrieved policy chunks only.

The model's category and confidence are inputs, never the final word: conditions 3 to 7
read the raw ticket text and the draft, so a confident misclassification cannot skip them.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.agent.draft_checks import looks_english, unverified_content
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
    order: Mapping[str, Any] | None  # the order snapshot the draft may quote from
    order_number: str | None
    cited_texts: Sequence[str]  # content of the cited policy chunks
    injection_signals: Sequence[str]
    invalid_citations: Sequence[str]


def approval_reasons(gate: GateInput) -> list[ApprovalReason]:
    """Every allow-list condition the reply fails. An empty list means auto-approve."""
    reasons: list[ApprovalReason] = []
    # 1. safe category
    if gate.category == "refund":
        reasons.append("refund_request")
    elif gate.category not in AUTO_APPROVABLE_CATEGORIES | {"complaint"}:
        reasons.append("category_not_auto_approvable")
    # 2. confidence
    if not gate.confidence >= gate.auto_approve_threshold:  # also catches NaN
        reasons.append("low_confidence")
    # 3. language
    if not looks_english(gate.ticket_text):
        reasons.append("non_english")
    # 4. money and complaints
    if mentions_money(gate.ticket_text):
        reasons.append("money_in_ticket")
    if mentions_money(gate.draft_reply):
        reasons.append("money_in_draft")
    if promises_money(gate.draft_reply):
        reasons.append("draft_promises_money")
    if gate.category == "complaint" or sounds_like_complaint(gate.ticket_text):
        reasons.append("complaint")
    # 5. verified draft content
    if unverified_content(gate.draft_reply, gate.order, gate.cited_texts, gate.order_number):
        reasons.append("draft_unverified_content")
    # 6. order lookup
    if gate.order_lookup == "not_found":
        reasons.append("order_not_found")
    if gate.order_email_mismatch:
        reasons.append("order_email_mismatch")
    # 7. injection and citations
    if gate.injection_signals:
        reasons.append("prompt_injection_suspected")
    if gate.invalid_citations:
        reasons.append("invalid_citations")
    if not gate.cited_texts:
        reasons.append("no_citations")
    return reasons
