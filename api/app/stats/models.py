"""The `/stats` response: tickets, approvals, LLM calls and a daily series for charts."""

from datetime import date, datetime

from pydantic import BaseModel, Field


class StatsWindow(BaseModel):
    days: int = Field(description="Calendar days (UTC), today included.")
    since: datetime = Field(description="Start of the first day, UTC.")
    until: datetime = Field(description="When the stats were computed.")


class TicketStats(BaseModel):
    """Tickets that arrived in the window (by `received_at`)."""

    total: int
    by_status: dict[str, int]
    by_category: dict[str, int] = Field(description="'unclassified' when the agent set none.")
    by_reply_status: dict[str, int] = Field(
        description="Reply delivery: none, pending, sending, sent, failed (only statuses "
        "that occur are listed)."
    )


class ApprovalStats(BaseModel):
    """Decisions on the window's tickets. Rates are null when nothing was decided."""

    auto_approved: int
    approved: int
    edited: int
    rejected: int
    pending: int = Field(description="Waiting for a person right now.")
    approval_rate: float | None = Field(
        description="Approved or auto-approved, of decided tickets: (auto + approved + "
        "edited) / decided. Counts decisions, not deliveries."
    )
    auto_approval_rate: float | None = Field(
        description="Auto-approved / (decided + pending): how much needs no person."
    )
    edit_rate: float | None = Field(description="Edited / tickets a person decided.")
    rejection_rate: float | None = Field(description="Rejected / tickets a person decided.")
    turnaround_p50_s: float | None = Field(
        description="Median seconds from ticket creation to a person's decision."
    )
    turnaround_p95_s: float | None


class ModelStats(BaseModel):
    model: str = Field(description="The model requested (LiteLLM name).")
    provider: str | None
    is_mock: bool
    calls: int
    errors: int
    timeouts: int
    fallbacks: int
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cost_usd: float = Field(description="Sum of known costs; see calls_without_cost.")
    calls_without_cost: int
    latency_p50_ms: float | None
    latency_p95_ms: float | None


class LLMStats(BaseModel):
    """Real (non-mock) attempts in the window (by `created_at`): retries count as calls.

    Mock-mode calls are only counted (`mock_calls`), so they never skew rates, latency
    or cost. `by_model` lists both, each row labelled with `is_mock`.
    """

    calls: int
    mock_calls: int = Field(description="Answered by mock mode: excluded from the rest.")
    mock_estimated_tokens: int = Field(description="Tokens of mock calls (chars / 4).")
    error_rate: float | None = Field(description="status 'error' / calls.")
    timeout_rate: float | None = Field(description="status 'timeout' / calls.")
    fallback_rate: float | None = Field(description="Attempts on the fallback model / calls.")
    latency_p50_ms: float | None
    latency_p95_ms: float | None
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cost_usd: float = Field(
        description="Sum of known costs. A lower bound when calls_without_cost > 0."
    )
    calls_without_cost: int = Field(
        description="Calls with tokens but no known price (failed calls have neither)."
    )
    tickets_with_calls: int
    cost_per_ticket_usd: float | None = Field(
        description="Known cost of calls made for tickets / tickets with calls."
    )
    by_model: list[ModelStats]


class DailyPoint(BaseModel):
    day: date
    tickets: int = Field(description="Tickets that arrived that day (UTC).")
    llm_calls: int = Field(description="Real (non-mock) calls that day.")
    mock_calls: int
    cost_usd: float = Field(description="Known cost of real calls made that day.")
    approval_rate: float | None = Field(
        description="Of that day's decided tickets: share approved or auto-approved "
        "(a decision, not a delivery)."
    )


class Stats(BaseModel):
    window: StatsWindow
    tickets: TicketStats
    approvals: ApprovalStats
    llm: LLMStats
    daily: list[DailyPoint]
