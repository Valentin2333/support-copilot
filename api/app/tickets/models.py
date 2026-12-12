"""Ticket models: what callers send in, and what the API returns."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator

from app.agent.schemas import (
    FIND_ORDERS_TOOL,
    LOOKUP_ORDER_TOOL,
    NO_ORDERS_RESULT,
    ORDER_NOT_FOUND_RESULT,
    ApprovalReason,
    Category,
    FailureReason,
)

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
# The ticket list's sort order, by received_at.
TicketOrder = Literal["newest", "oldest"]
# What the agent's order lookup found (see `Ticket.order_lookup`).
OrderLookupResult = Literal[
    "found",  # the order named in the ticket, and it belongs to the sender
    "email_mismatch",  # the named order exists but belongs to another email address
    "not_found",  # no order with the named number
    "found_by_email",  # no number named; the sender's most recent order was used
    "none_for_email",  # no number named, and the sender has no orders
    "not_looked_up",  # the agent did not need an order
]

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
    decision_action: DecisionActionColumn | None
    reply_status: ReplyStatus = Field(
        description="Delivery of final_reply: none (nothing to send), pending, sending, "
        "sent or failed. Only email tickets (source n8n) are ever sent."
    )
    failure_reason: FailureReason | None = Field(
        default=None,
        description="Why a failed ticket failed, machine-readable: 'llm_budget' (the daily "
        "LLM budget was reached; reprocess it after it resets), or null (any other failure, "
        "or not failed). Cleared when a new run starts. More values may be added.",
    )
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
    decided_by: str | None
    decided_at: datetime | None
    decision_note: str | None
    error: str | None
    reprocessed_by: str | None = Field(
        default=None, description="The operator who last sent the failed ticket back to the agent."
    )
    reprocessed_at: datetime | None = None
    reply_claimed_at: datetime | None = Field(
        description="When the sender claimed the reply; a retry of a reply stuck in "
        "'sending' is allowed 15 minutes after this."
    )
    reply_sent_at: datetime | None
    reply_error: str | None = Field(
        description="Why the reply was not sent: the sender's short error when 'failed', or, "
        "with reply_status 'none' on an approved email ticket, the API's reason (today only "
        "demo mode: 'not emailed: ...')."
    )
    reply_retried_by: str | None = Field(
        default=None, description="The operator who last put the reply back in the queue."
    )
    reply_retried_at: datetime | None = None
    llm_usage: LLMUsage | None = Field(
        default=None, description="Filled in by the detail endpoint."
    )

    @computed_field(  # type: ignore[prop-decorator]
        description="What the order lookup found; null until the agent has run. Read from "
        "the lookup's tool call and the policy gate's reasons, so it needs no column."
    )
    @property
    def order_lookup(self) -> OrderLookupResult | None:
        return order_lookup_result(self.status, self.tool_calls, self.approval_reasons)


class TicketPage(BaseModel):
    items: list[TicketSummary]
    next_cursor: str | None = Field(
        description="Pass as `cursor` to get the next page; null on the last page."
    )


class TicketCounts(BaseModel):
    """Live counts for the dashboard's navigation badges (all tickets, any age)."""

    total: int
    by_status: dict[TicketStatus, int] = Field(description="Every status, zeros included.")
    replies_failed: int = Field(description="Replies the sender reported as failed.")
    replies_stuck: int = Field(
        description="Replies in 'sending' for 15 minutes or more (retry is allowed)."
    )


@dataclass(frozen=True)
class StatusCount:
    status: TicketStatus
    tickets: int
    replies_failed: int
    replies_stuck: int


@dataclass(frozen=True)
class FormUsage:
    """Tickets of one source that reached the API in the last hour and the last 24 hours,
    and the oldest of each (null when there is none). `now` is the database's clock."""

    last_hour: int
    oldest_last_hour: datetime | None
    last_day: int
    oldest_last_day: datetime | None
    now: datetime


def order_lookup_result(
    status: TicketStatus, tool_calls: list[ToolCall], reasons: list[ApprovalReason]
) -> OrderLookupResult | None:
    if status in ("received", "processing"):
        return None
    tools = {call.tool: call for call in tool_calls}
    if LOOKUP_ORDER_TOOL in tools:
        if tools[LOOKUP_ORDER_TOOL].result == ORDER_NOT_FOUND_RESULT:
            return "not_found"
        return "email_mismatch" if "order_email_mismatch" in reasons else "found"
    if FIND_ORDERS_TOOL in tools:
        no_orders = tools[FIND_ORDERS_TOOL].result == NO_ORDERS_RESULT
        return "none_for_email" if no_orders else "found_by_email"
    # A failed run may have stopped before the lookup: then nothing is known.
    return None if status == "failed" else "not_looked_up"


@dataclass(frozen=True)
class TicketFilters:
    statuses: tuple[TicketStatus, ...] = ()  # any of these; empty: every status
    category: Category | None = None
    approval_required: bool | None = None
    text: str | None = None  # matched against subject and customer email


@dataclass(frozen=True)
class CreateTicketResult:
    ticket: Ticket
    created: bool  # False when a ticket with this message_id already existed
