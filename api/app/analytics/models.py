"""The weekly report's metrics: stored as jsonb in `weekly_reports` and served by the API.

Rates are null when their denominator is zero, never a misleading 0%. Costs are null
when no call in the group has a known price, never a guessed zero; `calls_without_cost`
says how many priced-less calls a total leaves out. Nothing here holds ticket text,
names or email addresses: only counts, rates, reason codes, model names and ticket ids.
"""

from datetime import date, datetime

from pydantic import BaseModel, Field

REPORT_VERSION = 1


class WeekInfo(BaseModel):
    start: date = Field(description="Monday, UTC.")
    end: date = Field(description="The next Monday (exclusive).")
    generated_at: datetime
    is_complete: bool = Field(description="Generated after the week ended: numbers are final.")


class CountShare(BaseModel):
    key: str
    count: int
    share: float | None = Field(description="count / the total the list is a breakdown of.")


class DayCount(BaseModel):
    day: date
    tickets: int


class VolumeMetrics(BaseModel):
    """Tickets that arrived in the week (by `received_at`)."""

    tickets: int
    previous_week_tickets: int
    change: int = Field(description="tickets - previous_week_tickets.")
    change_rate: float | None = Field(description="change / previous week; null if it had none.")
    by_day: list[DayCount]
    by_status: dict[str, int]
    by_source: dict[str, int]


class TopIssues(BaseModel):
    categories: list[CountShare] = Field(description="'unclassified' when the agent set none.")
    approval_reasons: list[CountShare] = Field(
        description="Reason codes from the policy gate, by how many tickets raised them. "
        "Share is of tickets that raised at least one reason."
    )
    tickets_with_reasons: int


class ApprovalMetrics(BaseModel):
    """Same definitions as `/stats`, plus the p90 of the time to a person's decision."""

    auto_approved: int
    approved: int
    edited: int
    rejected: int
    pending: int
    approval_rate: float | None = Field(description="(auto + approved + edited) / decided.")
    auto_approval_rate: float | None = Field(description="auto / (decided + pending).")
    edit_rate: float | None = Field(description="edited / decided by a person.")
    rejection_rate: float | None = Field(description="rejected / decided by a person.")
    decision_time_p50_s: float | None = Field(
        description="Median seconds from ticket creation to a person's decision."
    )
    decision_time_p90_s: float | None


class DeliveryMetrics(BaseModel):
    """Reply delivery through the outbox (`reply_status`)."""

    by_reply_status: dict[str, int]
    to_send: int = Field(description="Tickets with a reply to deliver (status other than none).")
    sent_rate: float | None = Field(description="sent / to_send.")
    failed_rate: float | None = Field(description="failed / to_send.")


class ModelCost(BaseModel):
    model: str
    calls: int
    errors: int
    cost_usd: float | None
    calls_without_cost: int
    latency_p50_ms: float | None


class LLMMetrics(BaseModel):
    """Real (non-mock) attempts logged in the week (by `created_at`); retries count."""

    calls: int
    errors: int
    timeouts: int
    error_rate: float | None = Field(description="status 'error' / calls.")
    timeout_rate: float | None = Field(description="status 'timeout' / calls.")
    fallback_rate: float | None
    latency_p50_ms: float | None
    latency_p95_ms: float | None
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float | None = Field(
        description="Sum of known costs; null when no call has one. A lower bound when "
        "calls_without_cost > 0."
    )
    calls_without_cost: int = Field(description="Calls with tokens but no known price.")
    tickets_with_calls: int
    cost_per_ticket_usd: float | None = Field(
        description="Known cost of calls made for tickets / tickets with calls."
    )
    cost_per_ticket_is_lower_bound: bool
    by_model: list[ModelCost]


class MockMetrics(BaseModel):
    """Mock-mode calls: counted apart so they never skew cost, latency or rates."""

    calls: int
    estimated_tokens: int
    tickets_with_calls: int


class FailureMetrics(BaseModel):
    failed: int
    failure_rate: float | None = Field(description="failed / tickets.")
    ticket_ids: list[str] = Field(description="Up to 20 failed tickets, oldest first.")


class WeeklyMetrics(BaseModel):
    report_version: int = REPORT_VERSION
    week: WeekInfo
    volume: VolumeMetrics
    top_issues: TopIssues
    approvals: ApprovalMetrics
    delivery: DeliveryMetrics
    llm: LLMMetrics
    mock_llm: MockMetrics
    failures: FailureMetrics


class WeeklyReportSummary(BaseModel):
    week_start: date
    generated_at: datetime
    is_complete: bool


class WeeklyReport(WeeklyReportSummary):
    metrics: WeeklyMetrics
    markdown: str
