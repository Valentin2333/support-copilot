"""The weekly report's transforms and rendering, on hand-built rows (no database)."""

import json
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import pytest

from app.analytics.models import WeeklyMetrics
from app.analytics.render import render_markdown
from app.analytics.transform import (
    UNRECOGNIZED_REASON,
    build_metrics,
    calls_frame,
    reason_codes,
    tickets_frame,
)
from app.analytics.weeks import WeekWindow, due_weeks, last_complete_week, week_containing

WEEK = WeekWindow(date(2026, 12, 7))  # Monday
MONDAY = datetime(2026, 12, 7, tzinfo=UTC)
AFTER_THE_WEEK = datetime(2026, 12, 14, 2, tzinfo=UTC)
GRACE_DAYS = 7
AFTER_THE_GRACE = datetime(2026, 12, 21, 2, tzinfo=UTC)

_ticket_number = 0


def ticket(received_at: datetime = MONDAY + timedelta(hours=9), **overrides: Any) -> dict[str, Any]:
    global _ticket_number
    _ticket_number += 1
    row: dict[str, Any] = {
        "id": f"00000000-0000-0000-0000-{_ticket_number:012d}",
        "status": "awaiting_approval",
        "category": "order_status",
        "source": "n8n",
        "received_at": received_at,
        "created_at": received_at,
        "decided_at": None,
        "decision_action": None,
        "approval_reasons": [],
        "reply_status": "none",
    }
    return row | overrides


def call(created_at: datetime = MONDAY + timedelta(hours=9), **overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "ticket_id": None,
        "purpose": "classify",
        "model_requested": "openrouter/anthropic/claude-haiku-5.5",
        "prompt_tokens": 600,
        "completion_tokens": 60,
        "total_tokens": 660,
        "cost_usd": Decimal("0.00009000"),
        "latency_ms": 800,
        "status": "ok",
        "fallback_used": False,
        "is_mock": False,
        "created_at": created_at,
    }
    return row | overrides


def metrics(
    tickets: list[dict[str, Any]],
    calls: list[dict[str, Any]] | None = None,
    *,
    previous: int = 0,
    generated_at: datetime = AFTER_THE_GRACE,
) -> WeeklyMetrics:
    return build_metrics(
        tickets_frame(tickets),
        calls_frame(calls or []),
        previous_week_tickets=previous,
        window=WEEK,
        generated_at=generated_at,
        grace_days=GRACE_DAYS,
    )


# --- Weeks ---------------------------------------------------------------------------


def test_a_week_runs_from_monday_to_monday_in_utc() -> None:
    assert WEEK.since == datetime(2026, 12, 7, tzinfo=UTC)
    assert WEEK.until == datetime(2026, 12, 14, tzinfo=UTC)
    assert WEEK.previous.start == date(2026, 11, 30)
    with pytest.raises(ValueError, match="Monday"):
        WeekWindow(date(2026, 12, 8))


def test_the_week_of_a_moment_is_decided_in_utc() -> None:
    # Monday 00:30 in Brussels is still Sunday in UTC: the previous week.
    brussels = timezone(timedelta(hours=1))
    assert week_containing(datetime(2026, 12, 14, 0, 30, tzinfo=brussels)).start == date(
        2026, 12, 7
    )
    assert week_containing(datetime(2026, 12, 14, 0, tzinfo=UTC)).start == date(2026, 12, 14)
    assert last_complete_week(datetime(2026, 12, 14, 0, 30, tzinfo=UTC)).start == date(2026, 12, 7)
    assert last_complete_week(datetime(2026, 12, 13, 23, 59, tzinfo=UTC)).start == date(
        2026, 11, 30
    )


# --- Empty, boundaries --------------------------------------------------------------


def test_an_empty_week_has_zero_counts_and_null_rates_and_costs() -> None:
    m = metrics([], [])

    assert m.volume.tickets == 0
    assert [day.tickets for day in m.volume.by_day] == [0] * 7
    assert m.volume.change_rate is None
    assert m.top_issues.categories == []
    assert m.approvals.approval_rate is None
    assert m.approvals.decision_time_p50_s is None
    assert m.delivery.sent_rate is None
    assert m.llm.calls == 0
    assert m.llm.cost_usd is None
    assert m.llm.cost_per_ticket_usd is None
    assert m.llm.latency_p50_ms is None
    assert m.mock_llm.calls == 0
    assert m.failures.failure_rate is None
    markdown = render_markdown(m)
    assert "No real LLM calls were logged this week." in markdown
    assert "n/a" in markdown


def test_rows_belong_to_the_week_by_their_utc_time() -> None:
    plus_two = timezone(timedelta(hours=2))
    rows = [
        ticket(datetime(2026, 12, 6, 23, 59, 59, tzinfo=UTC)),  # Sunday before: out
        ticket(datetime(2026, 12, 7, 1, 0, tzinfo=plus_two)),  # Sunday 23:00 UTC: out
        ticket(datetime(2026, 12, 7, 0, 0, tzinfo=UTC)),  # Monday 00:00: in
        ticket(datetime(2026, 12, 14, 1, 59, tzinfo=plus_two)),  # Sunday 23:59 UTC: in
        ticket(datetime(2026, 12, 14, 0, 0, tzinfo=UTC)),  # next Monday: out
    ]
    calls = [
        call(datetime(2026, 12, 6, 23, 59, tzinfo=UTC)),
        call(datetime(2026, 12, 7, 0, 0, tzinfo=UTC)),
        call(datetime(2026, 12, 14, 0, 0, tzinfo=UTC)),
    ]

    m = metrics(rows, calls)

    assert m.volume.tickets == 2
    by_day = {day.day: day.tickets for day in m.volume.by_day}
    assert by_day[date(2026, 12, 7)] == 1
    assert by_day[date(2026, 12, 13)] == 1
    assert m.llm.calls == 1


def test_week_over_week_change() -> None:
    six = [ticket() for _ in range(6)]
    assert metrics(six, previous=4).volume.change == 2
    assert metrics(six, previous=4).volume.change_rate == pytest.approx(0.5)
    assert metrics(six, previous=0).volume.change_rate is None
    assert metrics([], previous=3).volume.change_rate == pytest.approx(-1.0)


def test_a_report_is_partial_then_open_for_the_grace_period_then_complete() -> None:
    during = metrics([], generated_at=datetime(2026, 12, 13, 2, tzinfo=UTC))
    open_week = metrics([], generated_at=AFTER_THE_WEEK)
    last_open = metrics([], generated_at=datetime(2026, 12, 20, 23, 59, tzinfo=UTC))
    closed = metrics([], generated_at=AFTER_THE_GRACE)

    assert [m.week.state for m in (during, open_week, last_open, closed)] == [
        "partial",
        "open",
        "open",
        "complete",
    ]
    assert [m.week.is_complete for m in (during, open_week, closed)] == [False, False, True]
    assert closed.week.closes_at == datetime(2026, 12, 21, tzinfo=UTC)
    assert "Snapshot at 2026-12-13 02:00 UTC. The week is not over yet" in render_markdown(during)
    assert "stays open until 2026-12-21 00:00 UTC (a 7-day grace period)" in render_markdown(
        open_week
    )
    assert (
        "Closed after a 7-day grace period; decisions after 2026-12-21 02:00 UTC are not "
        "included." in render_markdown(closed)
    )


def test_a_decision_after_the_week_but_within_the_grace_period_is_counted() -> None:
    created = MONDAY + timedelta(days=6, hours=22)  # Sunday night
    sunday_ticket = ticket(
        created,
        status="approved",
        decision_action="approve",
        decided_at=created + timedelta(hours=11),  # Monday morning
    )

    m = metrics([sunday_ticket], generated_at=AFTER_THE_WEEK)

    assert m.week.state == "open"
    assert m.approvals.approved == 1
    assert m.approvals.decision_time_p50_s == pytest.approx(11 * 3600)


# --- Top issues ---------------------------------------------------------------------


def test_top_issues_rank_categories_and_count_each_reason_once_per_ticket() -> None:
    rows = [
        ticket(category="refund", approval_reasons=["refund_request", "money_in_ticket"]),
        ticket(category="refund", approval_reasons=["refund_request", "refund_request"]),
        ticket(category="complaint", approval_reasons=["complaint"]),
        ticket(category=None, status="failed"),
    ]

    issues = metrics(rows).top_issues

    assert [(c.key, c.count) for c in issues.categories] == [
        ("refund", 2),
        ("complaint", 1),
        ("unclassified", 1),
    ]
    assert issues.categories[0].share == pytest.approx(0.5)
    assert issues.tickets_with_reasons == 3
    assert [(r.key, r.count) for r in issues.approval_reasons] == [
        ("refund_request", 2),
        ("complaint", 1),
        ("money_in_ticket", 1),
    ]
    assert issues.approval_reasons[0].share == pytest.approx(2 / 3)


def test_anything_but_a_known_reason_code_is_replaced_so_no_text_can_leak() -> None:
    rows = [ticket(approval_reasons=["refund_request", "Please refund me, jan@example.com"])]

    m = metrics(rows)

    keys = [reason.key for reason in m.top_issues.approval_reasons]
    assert keys == ["refund_request", UNRECOGNIZED_REASON]
    assert "jan@example.com" not in m.model_dump_json()


def test_reason_codes_survive_any_jsonb_value() -> None:
    odd: list[object] = ["complaint", 42, None, {"code": "refund_request"}, ["x"], True]

    assert reason_codes(odd) == ["complaint"] + [UNRECOGNIZED_REASON] * 5
    assert reason_codes({"not": "a list"}) == []
    assert reason_codes(None) == []
    m = metrics([ticket(approval_reasons=odd)])
    assert {r.key for r in m.top_issues.approval_reasons} == {"complaint", UNRECOGNIZED_REASON}


def test_customer_text_columns_never_reach_the_report() -> None:
    row = ticket() | {
        "subject": "Order for Zoë Quist",
        "body": "My card ends in 4242",
        "customer_email": "zoe.quist@example.com",
        "customer_name": "Zoë Quist",
    }

    m = metrics([row])
    stored = json.dumps(m.model_dump(mode="json")) + render_markdown(m)

    for secret in ("Zoë", "4242", "zoe.quist@example.com"):
        assert secret not in stored
    assert "subject" not in tickets_frame([row]).columns


# --- Approvals, delivery, failures ---------------------------------------------------


def test_approval_rates_and_decision_times() -> None:
    created = MONDAY + timedelta(hours=8)

    def decided(action: str, minutes: float, status: str) -> dict[str, Any]:
        return ticket(
            created,
            status=status,
            decision_action=action,
            decided_at=created + timedelta(minutes=minutes),
        )

    rows = [
        decided("auto", 0, "auto_approved"),
        decided("approve", 10, "approved"),
        decided("approve", 20, "approved"),
        decided("edit", 30, "approved"),
        decided("reject", 40, "rejected"),
        ticket(status="awaiting_approval"),
    ]

    a = metrics(rows).approvals

    assert (a.auto_approved, a.approved, a.edited, a.rejected, a.pending) == (1, 2, 1, 1, 1)
    assert a.approval_rate == pytest.approx(4 / 5)
    assert a.auto_approval_rate == pytest.approx(1 / 6)
    assert a.edit_rate == pytest.approx(1 / 4)
    assert a.rejection_rate == pytest.approx(1 / 4)
    # Only a person's decisions: 10, 20, 30, 40 minutes. Linear interpolation like
    # percentile_cont: median 25 min, p90 = 30 + 0.7 * 10 = 37 min.
    assert a.decision_time_p50_s == pytest.approx(25 * 60)
    assert a.decision_time_p90_s == pytest.approx(37 * 60)


def test_the_approval_rate_is_labelled_as_decisions_not_deliveries() -> None:
    # D-52: approved replies are not always sent (demo mode, test tickets), so the label
    # must not say "sent".
    decided_at = MONDAY + timedelta(hours=10)
    rows = [ticket(status="approved", decision_action="approve", decided_at=decided_at)]

    markdown = render_markdown(metrics(rows))

    assert "| Approval rate (approved or auto-approved, of decided tickets) | " in markdown
    assert "reply sent" not in markdown


def test_reply_delivery_rates_count_only_replies_to_send() -> None:
    rows = [
        ticket(reply_status="none"),
        ticket(reply_status="sent"),
        ticket(reply_status="sent"),
        ticket(reply_status="failed"),
        ticket(reply_status="pending"),
    ]

    d = metrics(rows).delivery

    assert d.to_send == 4
    assert d.sent_rate == pytest.approx(0.5)
    assert d.failed_rate == pytest.approx(0.25)
    assert d.by_reply_status == {"sent": 2, "failed": 1, "none": 1, "pending": 1}


def test_failed_tickets_are_listed_oldest_first() -> None:
    late = ticket(MONDAY + timedelta(days=2), status="failed")
    early = ticket(MONDAY + timedelta(days=1), status="failed")
    rows = [late, early, ticket(), ticket()]

    f = metrics(rows).failures

    assert f.failed == 2
    assert f.failure_rate == pytest.approx(0.5)
    assert f.ticket_ids == [early["id"], late["id"]]


# --- LLM cost -----------------------------------------------------------------------


def test_cost_latency_and_rates_of_real_calls() -> None:
    a, b = ticket(), ticket()
    rows = [
        call(ticket_id=a["id"], cost_usd=Decimal("0.001"), latency_ms=100),
        call(ticket_id=a["id"], cost_usd=Decimal("0.002"), latency_ms=200, purpose="draft"),
        call(ticket_id=b["id"], cost_usd=Decimal("0.003"), latency_ms=300),
        call(
            ticket_id=b["id"],
            status="timeout",
            prompt_tokens=None,
            completion_tokens=None,
            total_tokens=None,
            cost_usd=None,
            latency_ms=400,
            fallback_used=True,
        ),
        call(cost_usd=Decimal("0.010"), purpose="embed", latency_ms=50),  # no ticket
    ]

    llm = metrics([a, b], rows).llm

    assert llm.calls == 5
    assert llm.cost_usd == pytest.approx(0.016)
    assert llm.calls_without_cost == 0  # the timeout has no tokens: not "unpriced"
    assert llm.tickets_with_calls == 2
    assert llm.cost_per_ticket_usd == pytest.approx(0.003)
    assert not llm.cost_per_ticket_is_lower_bound
    assert llm.timeout_rate == pytest.approx(0.2)
    assert llm.error_rate == pytest.approx(0.0)
    assert llm.fallback_rate == pytest.approx(0.2)
    assert llm.latency_p50_ms == pytest.approx(200)
    assert llm.latency_p95_ms == pytest.approx(380)
    assert llm.prompt_tokens == 4 * 600


def test_unknown_costs_are_counted_never_added_as_zero() -> None:
    t = ticket()
    unknown = call(ticket_id=t["id"], cost_usd=None)

    only_unknown = metrics([t], [unknown, unknown])
    assert only_unknown.llm.cost_usd is None
    assert only_unknown.llm.calls_without_cost == 2
    assert only_unknown.llm.cost_per_ticket_usd is None
    assert only_unknown.llm.cost_per_ticket_is_lower_bound

    mixed = metrics([t], [unknown, call(ticket_id=t["id"], cost_usd=Decimal("0.004"))])
    assert mixed.llm.cost_usd == pytest.approx(0.004)
    assert mixed.llm.calls_without_cost == 1
    assert mixed.llm.cost_per_ticket_is_lower_bound
    markdown = render_markdown(mixed)
    assert "$0.0040 (lower bound: 1 calls without a known price)" in markdown
    assert "unknown (2 calls without a known price)" in render_markdown(only_unknown)


def test_a_mock_only_week_reports_mock_calls_apart() -> None:
    t = ticket()
    mock = call(
        ticket_id=t["id"],
        model_requested="mock/deterministic-v1",
        cost_usd=Decimal(0),
        latency_ms=0,
        is_mock=True,
        total_tokens=500,
    )

    m = metrics([t], [mock, mock, mock])

    assert m.llm.calls == 0
    assert m.llm.cost_usd is None  # not $0: nothing real was paid for or measured
    assert m.llm.latency_p50_ms is None
    assert m.llm.by_model == []
    assert (m.mock_llm.calls, m.mock_llm.estimated_tokens, m.mock_llm.tickets_with_calls) == (
        3,
        1500,
        1,
    )
    assert "Mock-mode calls (left out of everything above): 3" in render_markdown(m)


def test_cost_per_model() -> None:
    rows = [
        call(model_requested="m/a", cost_usd=Decimal("0.001")),
        call(model_requested="m/a", cost_usd=None),
        call(model_requested="m/b", status="error", prompt_tokens=None, cost_usd=None),
        call(model_requested="m/b", status="timeout", prompt_tokens=None, cost_usd=None),
    ]

    by_model = {row.model: row for row in metrics([], rows).llm.by_model}

    assert by_model["m/a"].calls == 2
    assert by_model["m/a"].cost_usd == pytest.approx(0.001)
    assert by_model["m/a"].calls_without_cost == 1
    assert by_model["m/b"].cost_usd is None
    assert by_model["m/b"].errors == 1  # status 'error' only, like /stats
    assert by_model["m/b"].timeouts == 1


def test_the_markdown_covers_every_section() -> None:
    markdown = render_markdown(metrics([ticket(category="refund")], [call()], previous=2))

    for heading in (
        "# Weekly report: 2026-12-07 to 2026-12-13 (UTC)",
        "## Volume",
        "## Top issues",
        "## Approvals",
        "## Reply delivery",
        "## LLM usage (real calls)",
        "## Failed tickets",
    ):
        assert heading in markdown
    assert "Tickets: **1** (previous week 2, -1, -50.0%)" in markdown
    assert "Closed after a 7-day grace period" in markdown


# --- Which weeks the nightly job regenerates ------------------------------------------


def starts(weeks: list[WeekWindow]) -> list[date]:
    return [week.start for week in weeks]


def test_due_weeks_follow_a_week_from_partial_through_open_to_closed() -> None:
    # The week of 2026-12-07 ends 2026-12-14 00:00 and closes 2026-12-21 00:00.
    saturday = datetime(2026, 12, 12, 2, tzinfo=UTC)
    monday = datetime(2026, 12, 14, 2, tzinfo=UTC)
    next_sunday = datetime(2026, 12, 20, 2, tzinfo=UTC)
    closing_monday = datetime(2026, 12, 21, 2, tzinfo=UTC)
    later = datetime(2026, 12, 22, 2, tzinfo=UTC)

    # Partial: the current week, plus the one before, still within its grace period.
    assert starts(due_weeks(saturday, 7, [])) == [date(2026, 11, 30), date(2026, 12, 7)]
    # Open: regenerated every night of the grace period, along with the new week.
    assert starts(due_weeks(monday, 7, [date(2026, 12, 7)])) == [
        date(2026, 12, 7),
        date(2026, 12, 14),
    ]
    assert starts(due_weeks(next_sunday, 7, [date(2026, 12, 7), date(2026, 12, 14)])) == [
        date(2026, 12, 7),
        date(2026, 12, 14),
    ]
    # The first run after the grace period regenerates it once more, which closes it...
    assert starts(due_weeks(closing_monday, 7, [date(2026, 12, 7), date(2026, 12, 14)])) == [
        date(2026, 12, 7),
        date(2026, 12, 14),
        date(2026, 12, 21),
    ]
    # ...and once stored as complete it is no longer due.
    assert starts(due_weeks(later, 7, [date(2026, 12, 14), date(2026, 12, 21)])) == [
        date(2026, 12, 14),
        date(2026, 12, 21),
    ]


def test_without_a_grace_period_a_week_closes_at_the_first_run_after_it() -> None:
    monday = datetime(2026, 12, 14, 2, tzinfo=UTC)
    assert starts(due_weeks(monday, 0, [date(2026, 12, 7)])) == [
        date(2026, 12, 7),
        date(2026, 12, 14),
    ]
    assert starts(due_weeks(monday, 0, [])) == [date(2026, 12, 14)]
