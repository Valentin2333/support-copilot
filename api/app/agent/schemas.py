"""Types shared by the agent: categories, reason codes, LLM outputs and state records.

State records are TypedDicts of plain JSON values (no Pydantic objects), so the
checkpointer can store them and the ticket repository can write them to jsonb as is.
"""

from datetime import datetime
from typing import Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field, model_validator

Category = Literal["order_status", "refund", "return", "product_question", "complaint", "other"]
# Why a ticket failed, when the dashboard should treat it specially (tickets.failure_reason,
# migration 0009). Any other failure has none. Add values here and in the migration's CHECK.
FailureReason = Literal["llm_budget"]
CATEGORIES: tuple[Category, ...] = (
    "order_status",
    "refund",
    "return",
    "product_question",
    "complaint",
    "other",
)
# The only categories a reply may go out for without a person looking at it.
AUTO_APPROVABLE_CATEGORIES: frozenset[Category] = frozenset({"order_status", "product_question"})
# Categories for which the agent looks up an order even if the ticket names none.
ORDER_CATEGORIES: frozenset[Category] = frozenset({"order_status", "refund", "return", "complaint"})

# The order tools' names and their "nothing found" results, as recorded in tool_calls.
# The ticket detail reads them back (app/tickets/models.py `order_lookup_result`).
LOOKUP_ORDER_TOOL = "lookup_order"
FIND_ORDERS_TOOL = "find_orders_by_email"
ORDER_NOT_FOUND_RESULT = "not found"
NO_ORDERS_RESULT = "no orders"

ApprovalReason = Literal[
    "refund_request",  # classified as a refund request
    "money_in_ticket",  # the ticket mentions refunds, discounts, credits, amounts...
    "money_in_draft",  # the draft reply does
    "draft_promises_money",  # the draft reads like a promise of money (never allowed)
    "complaint",  # classified as a complaint, or the ticket uses complaint language
    "low_confidence",  # classification confidence below AUTO_APPROVE_THRESHOLD
    "order_not_found",  # the ticket names an order number that does not exist
    "order_email_mismatch",  # the named order belongs to a different email address
    "prompt_injection_suspected",
    "invalid_citations",  # the draft cited chunk IDs that were not retrieved
    "no_citations",  # the draft is not grounded in any policy chunk
    "category_not_auto_approvable",  # return or other
    "non_english",  # the ticket does not look like English; the text checks are tuned for it
    "draft_unverified_content",  # a link, contact detail or number not from order or policies
    "mixed_script",  # a word mixes Latin with Cyrillic or Greek letters (homoglyph trick)
    "credential_language",  # passwords, card numbers, log-ins, account verification
    "model_written_reply",  # no code-composed reply exists; only a person may send the draft
    "unrecognized_request",  # a sentence of the ticket is not something the reply answers
    "delivery_overdue",  # the parcel is well past its estimated delivery date
]

OrderLookup = Literal["not_needed", "found", "not_found", "found_by_email", "none_for_email"]
FinalStatus = Literal["auto_approved", "approved", "rejected"]
DecisionAction = Literal["approve", "edit", "reject"]


# --- LLM outputs ------------------------------------------------------------------


class TicketClassification(BaseModel):
    """What the classify step returns."""

    model_config = ConfigDict(extra="forbid")

    category: Category
    confidence: float = Field(ge=0.0, le=1.0, description="How sure the category is, 0 to 1.")
    order_number: str | None = Field(
        description="The order number the customer states, digits only, or null."
    )
    intent: str = Field(
        min_length=1, max_length=200, description="One short sentence: what the customer wants."
    )


class DraftReply(BaseModel):
    """What the draft step returns."""

    model_config = ConfigDict(extra="forbid")

    reply: str = Field(min_length=1, max_length=4000, description="The email to the customer.")
    cited_chunk_ids: list[str] = Field(
        max_length=8, description="IDs of the policy chunks the reply relies on."
    )
    decision_summary: str = Field(
        min_length=1,
        max_length=300,
        description="One or two sentences for staff: what was decided and why. No step-by-step.",
    )


# --- Human decision -----------------------------------------------------------------


class HumanDecision(BaseModel):
    """A staff member's decision on a ticket that waits for approval."""

    model_config = ConfigDict(extra="forbid")

    action: DecisionAction
    reply_text: str | None = Field(default=None, max_length=10_000)
    note: str | None = Field(default=None, max_length=2_000)

    @model_validator(mode="after")
    def reply_text_only_for_edit(self) -> "HumanDecision":
        has_text = self.reply_text is not None and bool(self.reply_text.strip())
        if self.action == "edit" and not has_text:
            raise ValueError("reply_text is required when action is 'edit'")
        if self.action != "edit" and self.reply_text is not None:
            raise ValueError("reply_text is only allowed when action is 'edit'")
        return self


class ResumePayload(BaseModel):
    """What `TicketAgent.resume` hands to the paused graph: the decision and who made it.

    Kept in the checkpoint, so the ticket row can be rebuilt from the graph if saving
    the row ever fails after the graph finished.
    """

    model_config = ConfigDict(extra="forbid")

    decision: HumanDecision
    decided_by: str = Field(min_length=1, max_length=200)
    decided_at: datetime


# --- State records ------------------------------------------------------------------


class TicketInput(TypedDict):
    ticket_id: str
    customer_email: str
    customer_name: str | None
    subject: str
    body: str
    received_at: str  # ISO 8601


class PolicyHitRecord(TypedDict):
    chunk_id: str
    doc_slug: str
    doc_title: str
    heading: str
    content: str
    content_hash: str
    score: float


class ToolCallRecord(TypedDict):
    tool: str
    input: dict[str, str | int | None]
    result: str  # short and human-readable; a failing tool fails the ticket instead


class HumanDecisionRecord(TypedDict):
    action: DecisionAction
    reply_text: str | None
    note: str | None
    decided_by: str
    decided_at: str  # ISO 8601
