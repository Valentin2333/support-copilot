"""The policy gate: plain code that decides whether a person must approve a reply.

The guarantee is structural: the model can propose, only code composes auto-sent
replies. A ticket is auto-approved only if `compose_reply` built a reply from verified
material (order facts, or a verbatim product FAQ answer) *and* every condition below
holds. The model's draft is never sent without a person. Each failed condition adds a
reason code the dashboard shows to the reviewer:

1. the category is one of the safe ones (order_status, product_question);
2. the model's confidence is at least AUTO_APPROVE_THRESHOLD;
3. the ticket looks like English, and every sentence of it is recognised as a greeting,
   sign-off, order reference or in-scope question (`ticket_scope.py`);
4. neither the ticket nor the draft mentions money, promises money, asks for
   credentials or mixes scripts, and the ticket has no strong complaint language;
5. the draft's links, contact details and numbers all come from the order or the cited
   policies;
6. the order lookup found nothing suspicious (unknown number, another customer's order,
   a parcel well past its estimated delivery);
7. no prompt-injection phrasing, and the draft cites retrieved policy chunks only;
8. a code-composed reply exists (otherwise `model_written_reply`).

Conditions 1 to 7 are defence in depth: a draft or ticket that trips them suggests the
request is about more than the composed reply answers, so a person looks.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from app.agent.draft_checks import looks_english, unverified_content
from app.agent.safety import (
    has_mixed_script,
    mentions_credentials,
    mentions_money,
    promises_money,
    sounds_like_complaint,
)
from app.agent.schemas import AUTO_APPROVABLE_CATEGORIES, ApprovalReason, Category, OrderLookup
from app.agent.ticket_scope import unrecognized_sentences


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
    composed_reply: str | None = None  # from compose_reply; None means only a draft exists
    sender_names: Sequence[str] = ()  # display name and email, to recognise a signature
    delivery_overdue: bool = False  # a shipment is well past its estimated delivery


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
    # 3. language, and nothing in the ticket beyond what the reply answers
    if not looks_english(gate.ticket_text):
        reasons.append("non_english")
    if gate.category in AUTO_APPROVABLE_CATEGORIES and unrecognized_sentences(
        gate.ticket_text, gate.category, gate.sender_names
    ):
        reasons.append("unrecognized_request")
    # 4. money, complaints, credentials, homoglyphs
    if mentions_money(gate.ticket_text):
        reasons.append("money_in_ticket")
    if mentions_money(gate.draft_reply):
        reasons.append("money_in_draft")
    if promises_money(gate.draft_reply):
        reasons.append("draft_promises_money")
    if gate.category == "complaint" or sounds_like_complaint(gate.ticket_text):
        reasons.append("complaint")
    if mentions_credentials(gate.ticket_text) or mentions_credentials(gate.draft_reply):
        reasons.append("credential_language")
    if has_mixed_script(gate.ticket_text) or has_mixed_script(gate.draft_reply):
        reasons.append("mixed_script")
    # 5. verified draft content
    if unverified_content(gate.draft_reply, gate.order, gate.cited_texts, gate.order_number):
        reasons.append("draft_unverified_content")
    # 6. order lookup
    if gate.order_lookup == "not_found":
        reasons.append("order_not_found")
    if gate.order_email_mismatch:
        reasons.append("order_email_mismatch")
    if gate.delivery_overdue:
        reasons.append("delivery_overdue")
    # 7. injection and citations
    if gate.injection_signals:
        reasons.append("prompt_injection_suspected")
    if gate.invalid_citations:
        reasons.append("invalid_citations")
    if not gate.cited_texts:
        reasons.append("no_citations")
    # 8. a reply composed by code: the model's draft is never sent without a person
    if gate.composed_reply is None:
        reasons.append("model_written_reply")
    return reasons
