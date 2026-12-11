"""Ticket models: what callers send in, and what the API returns."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.agent.schemas import ApprovalReason, Category

TicketStatus = Literal[
    "received",
    "processing",
    "awaiting_approval",
    "auto_approved",
    "approved",
    "rejected",
    "failed",
]
TicketSource = Literal["demo", "n8n", "test_form", "eval"]
DecisionActionColumn = Literal["auto", "approve", "edit", "reject"]
# Delivery of the final reply through the outbox (app/outbox). 'none': nothing to send.
ReplyStatus = Literal["none", "pending", "sending", "sent", "failed"]

MAX_BODY_CHARS = 20_000
EMAIL_SHAPE = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
MAX_EMAIL_CHARS = 254
MAX_NAME_CHARS = 200
MAX_SUBJECT_CHARS = 500


class NewTicket(BaseModel):
    """A customer email to turn into a ticket. `message_id` is the idempotency key."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    message_id: str = Field(min_length=1, max_length=255)
    customer_email: str = Field(max_length=MAX_EMAIL_CHARS, pattern=EMAIL_SHAPE)
    customer_name: str | None = Field(default=None, max_length=MAX_NAME_CHARS)
    subject: str = Field(max_length=MAX_SUBJECT_CHARS)
    body: str = Field(min_length=1, max_length=MAX_BODY_CHARS)
    source: TicketSource
    received_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("received_at")
    @classmethod
    def must_have_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("received_at needs a timezone")
        return value


class Citation(BaseModel):
    """A policy chunk the reply cites, as the agent saw it."""

    chunk_id: str
    doc_slug: str
    doc_title: str
    heading: str
    content: str
    content_hash: str
    score: float
    is_current: bool | None = Field(
        default=None,
        description="False if the policy text changed since the reply was drafted; "
        "null if the chunk is no longer indexed.",
    )


class ToolCall(BaseModel):
    tool: str
    input: dict[str, Any]
    result: str


class LLMUsage(BaseModel):
    """What the LLM calls for one ticket cost and took: every attempt, retries included."""

    calls: int = Field(description="Chat and embedding attempts logged for this ticket.")
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    tokens_estimated: bool = Field(description="True if any count is a mock-mode estimate.")
    cost_usd: float = Field(
        description="Sum of the known costs. A lower bound when calls_without_cost > 0."
    )
    calls_without_cost: int = Field(
        description="Calls with tokens but no known price (failed calls have neither)."
    )
    total_latency_ms: int = Field(description="Sum of all attempts' latencies.")
    errors: int
    timeouts: int
    fallback_used: bool
    is_mock: bool = Field(description="True if any call was answered by mock mode.")
    models: list[str] = Field(description="Models requested, in alphabetical order.")


class TicketSummary(BaseModel):
    """One row of the ticket list."""

    id: UUID
    message_id: str
    customer_email: str
    customer_name: str | None
    subject: str
    source: TicketSource
    received_at: datetime
    status: TicketStatus
    category: Category | None
    confidence: float | None
    order_number: str | None
    approval_required: bool | None
    approval_reasons: list[ApprovalReason]
    created_at: datetime
    updated_at: datetime
    llm_cost_usd: float | None = Field(
        default=None,
        description="Known LLM cost of this ticket so far; null if no call had a known cost.",
    )


class Ticket(TicketSummary):
    """Everything about one ticket, for the detail view."""

    body: str
    intent: str | None
    order_snapshot: dict[str, Any] | None
    citations: list[Citation]
    tool_calls: list[ToolCall]
    decision_summary: str | None
    draft_reply: str | None
    final_reply: str | None
    decision_action: DecisionActionColumn | None
    decided_by: str | None
    decided_at: datetime | None
    decision_note: str | None
    error: str | None
    reply_status: ReplyStatus = Field(
        description="Delivery of final_reply: none (nothing to send), pending, sending, "
        "sent or failed. Only tickets from the webhook (n8n, test_form) are ever sent."
    )
    reply_claimed_at: datetime | None = Field(
        description="When the sender claimed the reply; a retry of a reply stuck in "
        "'sending' is allowed 15 minutes after this."
    )
    reply_sent_at: datetime | None
    reply_error: str | None = Field(description="The sender's short error when 'failed'.")
    llm_usage: LLMUsage | None = Field(
        default=None, description="Filled in by the detail endpoint."
    )


class TicketPage(BaseModel):
    items: list[TicketSummary]
    next_cursor: str | None = Field(
        description="Pass as `cursor` to get the next page; null on the last page."
    )


@dataclass(frozen=True)
class TicketFilters:
    status: TicketStatus | None = None
    category: Category | None = None
    approval_required: bool | None = None
    text: str | None = None  # matched against subject and customer email


@dataclass(frozen=True)
class CreateTicketResult:
    ticket: Ticket
    created: bool  # False when a ticket with this message_id already existed
