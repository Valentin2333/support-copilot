"""The weekly report's metrics: stored as jsonb in `weekly_reports` and served by the API.

Rates are null when their denominator is zero, never a misleading 0%. Costs are null
when no call in the group has a known price, never a guessed zero; `calls_without_cost`
says how many priced-less calls a total leaves out. Nothing here holds ticket text,
names or email addresses: only counts, rates, reason codes, model names and ticket ids.
"""

from datetime import date, datetime

from pydantic import BaseModel, Field

from app.analytics.weeks import WeekState

# Bump when the shape of WeeklyMetrics changes. Stored reports of another version are
# served with `outdated: true` and no metrics (their markdown still reads fine) until
# they are regenerated: `python -m app.analytics.weekly_report --week <monday>`.
REPORT_VERSION = 2


class WeekInfo(BaseModel):
    start: date = Field(description="Monday, UTC.")
    end: date = Field(description="The next Monday (exclusive).")
    generated_at: datetime = Field(description="When the data was read: the snapshot time.")
    state: WeekState = Field(
        description="partial: the week is not over. open: over, but within the grace period, "
        "so late emails and decisions still count. complete: closed after the grace period; "
        "decisions after generated_at are not included."
    )
    grace_days: int
    closes_at: datetime = Field(description="End of the week plus the grace period.")
    is_complete: bool = Field(description="state == 'complete'.")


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
    """Same counts and rates as `/stats`. The time to a person's decision is reported as
    median and p90 (`/stats`: p50 and p95)."""

    auto_approved: int
    approved: int
    edited: int
    rejected: int
    pending: int
    approval_rate: float | None = Field(
        description="Approved or auto-approved, of decided tickets: (auto + approved + "
        "edited) / decided. Counts decisions, not deliveries."
    )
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
    """Real calls only (unlike `/stats`, whose per-model list also has mock rows)."""

    model: str
    calls: int
    errors: int = Field(description="status 'error'.")
    timeouts: int = Field(description="status 'timeout'.")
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
        description="Sum of known costs; null when no call has one (`/stats` shows 0 there). "
        "A lower bound when calls_without_cost > 0."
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
    report_version: int
    outdated: bool = Field(
        description="Stored by another report version: metrics are not served until the "
        "week is regenerated."
    )


class WeeklyReport(WeeklyReportSummary):
    metrics: WeeklyMetrics | None = Field(description="Null when outdated.")
    markdown: str
