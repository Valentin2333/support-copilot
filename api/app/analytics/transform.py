"""Transform: raw ticket and LLM-call rows into the weekly report's metrics, with Pandas.

`tickets_frame` and `calls_frame` turn database rows (dicts) into typed DataFrames;
`build_metrics` computes every number of the report from them. Both are pure, so the
unit tests build the frames by hand.

Rules shared with `/stats` (app/stats/queries.py):

- Tickets belong to the week they arrived in (`received_at`), LLM calls to the week
  they were logged in (`created_at`), both in UTC. `build_metrics` applies the week's
  bounds itself, so a row just outside the window can never leak in.
- Mock calls are counted apart and left out of every cost, latency, token and rate.
- A cost nobody knows stays unknown: it is counted in `calls_without_cost`, never
  added as 0.
- Error rate is status 'error' / calls, timeout rate status 'timeout' / calls.
- Percentiles use linear interpolation, like Postgres' `percentile_cont`.

Where the report differs from `/stats`:

- A cost total with no known cost at all is null (`/stats` sums to 0 and relies on
  `calls_without_cost` to say so), both overall and per model.
- `by_model` lists real calls only; `/stats` lists mock models too, marked `is_mock`.
- The time to a person's decision is reported as median and p90 (`/stats`: p50, p95).
- A week is a fixed Monday-to-Monday window, and a past week's report is a snapshot taken
  at `generated_at` (see app/analytics/weeks.py), not a rolling window up to now.
"""

from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any, get_args

import pandas as pd

from app.agent.schemas import ApprovalReason
from app.analytics.models import (
    ApprovalMetrics,
    CountShare,
    DayCount,
    DeliveryMetrics,
    FailureMetrics,
    LLMMetrics,
    MockMetrics,
    ModelCost,
    TopIssues,
    VolumeMetrics,
    WeekInfo,
    WeeklyMetrics,
)
from app.analytics.weeks import WeekWindow

# Only these columns are ever read: no subject, body, names or email addresses.
TICKET_COLUMNS = (
    "id",
    "status",
    "category",
    "source",
    "received_at",
    "created_at",
    "decided_at",
    "decision_action",
    "approval_reasons",
    "reply_status",
)
CALL_COLUMNS = (
    "ticket_id",
    "purpose",
    "model_requested",
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "cost_usd",
    "latency_ms",
    "status",
    "fallback_used",
    "is_mock",
    "created_at",
)

KNOWN_REASONS = frozenset(get_args(ApprovalReason))
UNRECOGNIZED_REASON = "unrecognized_code"
UNCLASSIFIED = "unclassified"
PERSON_ACTIONS = ("approve", "edit", "reject")
TOP_REASONS = 10
MAX_FAILED_IDS = 20


# --- Rows to frames ----------------------------------------------------------------


def tickets_frame(rows: Iterable[Mapping[str, Any]]) -> pd.DataFrame:
    frame = pd.DataFrame.from_records(
        [{column: row.get(column) for column in TICKET_COLUMNS} for row in rows],
        columns=list(TICKET_COLUMNS),
    )
    for column in ("received_at", "created_at", "decided_at"):
        frame[column] = pd.to_datetime(frame[column], utc=True)
    frame["id"] = frame["id"].map(str)
    frame["approval_reasons"] = frame["approval_reasons"].map(reason_codes)
    return frame


def calls_frame(rows: Iterable[Mapping[str, Any]]) -> pd.DataFrame:
    frame = pd.DataFrame.from_records(
        [{column: row.get(column) for column in CALL_COLUMNS} for row in rows],
        columns=list(CALL_COLUMNS),
    )
    frame["created_at"] = pd.to_datetime(frame["created_at"], utc=True)
    # numeric(14, 8) arrives as Decimal; None becomes NaN, which means "unknown".
    for column in ("cost_usd", "prompt_tokens", "completion_tokens", "total_tokens", "latency_ms"):
        frame[column] = pd.to_numeric(frame[column].map(optional_float), errors="coerce")
    frame["ticket_id"] = frame["ticket_id"].map(optional_str)
    frame["is_mock"] = frame["is_mock"].fillna(False).astype(bool)
    frame["fallback_used"] = frame["fallback_used"].fillna(False).astype(bool)
    return frame


def reason_codes(value: object) -> list[str]:
    """Reason codes only: anything that is not a known code (another string, a number,
    an object, null) is replaced by a marker, so no free text can reach the report
    through this column and no odd jsonb value can break it."""
    if not isinstance(value, list):
        return []
    return [
        code if isinstance(code, str) and code in KNOWN_REASONS else UNRECOGNIZED_REASON
        for code in value
    ]


def optional_str(value: object) -> str | None:
    """A UUID as text; None (which Pandas may have turned into NaN) stays None."""
    return None if value is None or pd.isna(value) else str(value)


def optional_float(value: object) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)  # type: ignore[arg-type]  # Decimal, int, float or str
    except (TypeError, ValueError):
        return None
    return None if pd.isna(number) else number


# --- Frames to metrics -------------------------------------------------------------


def build_metrics(
    tickets: pd.DataFrame,
    calls: pd.DataFrame,
    *,
    previous_week_tickets: int,
    window: WeekWindow,
    generated_at: datetime,
    grace_days: int,
) -> WeeklyMetrics:
    tickets = in_window(tickets, "received_at", window)
    calls = in_window(calls, "created_at", window)
    state = window.state(generated_at, grace_days)
    return WeeklyMetrics(
        week=WeekInfo(
            start=window.start,
            end=window.end,
            generated_at=generated_at,
            state=state,
            grace_days=grace_days,
            closes_at=window.closes_at(grace_days),
            is_complete=state == "complete",
        ),
        volume=volume_metrics(tickets, previous_week_tickets, window),
        top_issues=top_issues(tickets),
        approvals=approval_metrics(tickets),
        delivery=delivery_metrics(tickets),
        llm=llm_metrics(calls[~calls["is_mock"]]),
        mock_llm=mock_metrics(calls[calls["is_mock"]]),
        failures=failure_metrics(tickets),
    )


def in_window(frame: pd.DataFrame, column: str, window: WeekWindow) -> pd.DataFrame:
    moments = frame[column]
    inside = (moments >= pd.Timestamp(window.since)) & (moments < pd.Timestamp(window.until))
    return frame[inside]


def volume_metrics(tickets: pd.DataFrame, previous: int, window: WeekWindow) -> VolumeMetrics:
    total = len(tickets)
    per_day = tickets["received_at"].dt.date.value_counts()
    return VolumeMetrics(
        tickets=total,
        previous_week_tickets=previous,
        change=total - previous,
        change_rate=ratio(total - previous, previous),
        by_day=[DayCount(day=day, tickets=int(per_day.get(day, 0))) for day in window.days()],
        by_status=counts(tickets["status"]),
        by_source=counts(tickets["source"]),
    )


def top_issues(tickets: pd.DataFrame) -> TopIssues:
    categories = tickets["category"].fillna(UNCLASSIFIED)
    reasons = (
        tickets[["id", "approval_reasons"]]
        .explode("approval_reasons")
        .dropna(subset=["approval_reasons"])
        .drop_duplicates()  # a reason counts once per ticket
    )
    with_reasons = int(reasons["id"].nunique())
    return TopIssues(
        categories=ranked(categories, len(tickets)),
        approval_reasons=ranked(reasons["approval_reasons"], with_reasons)[:TOP_REASONS],
        tickets_with_reasons=with_reasons,
    )


def approval_metrics(tickets: pd.DataFrame) -> ApprovalMetrics:
    action = tickets["decision_action"]
    auto = int((action == "auto").sum())
    approved = int((action == "approve").sum())
    edited = int((action == "edit").sum())
    rejected = int((action == "reject").sum())
    pending = int((tickets["status"] == "awaiting_approval").sum())
    by_person = approved + edited + rejected
    decided = auto + by_person
    person = tickets[action.isin(PERSON_ACTIONS)]
    seconds = (person["decided_at"] - person["created_at"]).dt.total_seconds()
    return ApprovalMetrics(
        auto_approved=auto,
        approved=approved,
        edited=edited,
        rejected=rejected,
        pending=pending,
        approval_rate=ratio(auto + approved + edited, decided),
        auto_approval_rate=ratio(auto, decided + pending),
        edit_rate=ratio(edited, by_person),
        rejection_rate=ratio(rejected, by_person),
        decision_time_p50_s=quantile(seconds, 0.5),
        decision_time_p90_s=quantile(seconds, 0.9),
    )


def delivery_metrics(tickets: pd.DataFrame) -> DeliveryMetrics:
    by_status = counts(tickets["reply_status"])
    to_send = len(tickets) - by_status.get("none", 0)
    return DeliveryMetrics(
        by_reply_status=by_status,
        to_send=to_send,
        sent_rate=ratio(by_status.get("sent", 0), to_send),
        failed_rate=ratio(by_status.get("failed", 0), to_send),
    )


def llm_metrics(real: pd.DataFrame) -> LLMMetrics:
    calls = len(real)
    errors = int((real["status"] == "error").sum())
    timeouts = int((real["status"] == "timeout").sum())
    for_tickets = real[real["ticket_id"].notna()]
    ticket_cost = known_cost(for_tickets)
    tickets_with_calls = int(for_tickets["ticket_id"].nunique())
    return LLMMetrics(
        calls=calls,
        errors=errors,
        timeouts=timeouts,
        error_rate=ratio(errors, calls),
        timeout_rate=ratio(timeouts, calls),
        fallback_rate=ratio(int(real["fallback_used"].sum()), calls),
        latency_p50_ms=quantile(real["latency_ms"], 0.5),
        latency_p95_ms=quantile(real["latency_ms"], 0.95),
        prompt_tokens=int(real["prompt_tokens"].fillna(0).sum()),
        completion_tokens=int(real["completion_tokens"].fillna(0).sum()),
        cost_usd=known_cost(real),
        calls_without_cost=calls_without_cost(real),
        tickets_with_calls=tickets_with_calls,
        cost_per_ticket_usd=None if ticket_cost is None else ratio(ticket_cost, tickets_with_calls),
        cost_per_ticket_is_lower_bound=calls_without_cost(for_tickets) > 0,
        by_model=[
            model_cost(str(model), group)
            for model, group in real.groupby("model_requested", sort=True)
        ],
    )


def model_cost(model: str, calls: pd.DataFrame) -> ModelCost:
    return ModelCost(
        model=model,
        calls=len(calls),
        errors=int((calls["status"] == "error").sum()),
        timeouts=int((calls["status"] == "timeout").sum()),
        cost_usd=known_cost(calls),
        calls_without_cost=calls_without_cost(calls),
        latency_p50_ms=quantile(calls["latency_ms"], 0.5),
    )


def mock_metrics(mock: pd.DataFrame) -> MockMetrics:
    return MockMetrics(
        calls=len(mock),
        estimated_tokens=int(mock["total_tokens"].fillna(0).sum()),
        tickets_with_calls=int(mock["ticket_id"].dropna().nunique()),
    )


def failure_metrics(tickets: pd.DataFrame) -> FailureMetrics:
    failed = tickets[tickets["status"] == "failed"].sort_values(["received_at", "id"])
    return FailureMetrics(
        failed=len(failed),
        failure_rate=ratio(len(failed), len(tickets)),
        ticket_ids=[str(ticket_id) for ticket_id in failed["id"].head(MAX_FAILED_IDS)],
    )


# --- Helpers -----------------------------------------------------------------------


def known_cost(calls: pd.DataFrame) -> float | None:
    """Sum of the costs that are known; None when none is (never a guessed 0)."""
    known = calls["cost_usd"].dropna()
    return None if known.empty else float(known.sum())


def calls_without_cost(calls: pd.DataFrame) -> int:
    """Calls that used tokens but have no price. Failed calls have neither: not counted."""
    return int((calls["cost_usd"].isna() & calls["prompt_tokens"].notna()).sum())


def counts(values: pd.Series) -> dict[str, int]:
    """Value counts, most frequent first, ties by key."""
    tally = values.dropna().map(str).value_counts()
    pairs = [(str(key), int(n)) for key, n in tally.items()]
    return dict(sorted(pairs, key=lambda pair: (-pair[1], pair[0])))


def ranked(values: pd.Series, total: int) -> list[CountShare]:
    return [
        CountShare(key=key, count=count, share=ratio(count, total))
        for key, count in counts(values).items()
    ]


def quantile(values: pd.Series, q: float) -> float | None:
    present = pd.to_numeric(values, errors="coerce").dropna()
    return None if present.empty else float(present.quantile(q))


def ratio(part: float, whole: float) -> float | None:
    return None if not whole else float(part) / float(whole)
