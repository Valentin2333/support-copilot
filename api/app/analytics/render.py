"""Render the weekly metrics as markdown, for people (the dashboard and the CLI's --out)."""

from datetime import datetime, timedelta

from app.analytics.models import CountShare, LLMMetrics, WeeklyMetrics

DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def render_markdown(metrics: WeeklyMetrics) -> str:
    sections = [
        header(metrics),
        volume_section(metrics),
        issues_section(metrics),
        approvals_section(metrics),
        delivery_section(metrics),
        llm_section(metrics),
        failures_section(metrics),
    ]
    return "\n\n".join(sections) + "\n"


def header(m: WeeklyMetrics) -> str:
    week = m.week
    last_day = week.end - timedelta(days=1)
    return "\n".join(
        [
            f"# Weekly report: {week.start.isoformat()} to {last_day.isoformat()} (UTC)",
            "",
            state_line(m),
        ]
    )


def state_line(m: WeeklyMetrics) -> str:
    week = m.week
    at = timestamp(week.generated_at)
    days = f"{week.grace_days}-day grace period"
    if week.state == "complete":
        return f"Closed after a {days}; decisions after {at} UTC are not included."
    if week.state == "open":
        return (
            f"Snapshot at {at} UTC. The week is over but stays open until "
            f"{timestamp(week.closes_at)} UTC (a {days}), so late emails and decisions "
            "still change these numbers."
        )
    return f"Snapshot at {at} UTC. The week is not over yet; these numbers will change."


def timestamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M")


def volume_section(m: WeeklyMetrics) -> str:
    v = m.volume
    days = " · ".join(f"{DAY_NAMES[day.day.weekday()]} {day.tickets}" for day in v.by_day)
    return "\n".join(
        [
            "## Volume",
            "",
            f"- Tickets: **{v.tickets}** (previous week {v.previous_week_tickets}, "
            f"{signed(v.change)}, {signed_pct(v.change_rate)})",
            f"- Per day: {days}",
            f"- By status: {inline_counts(v.by_status)}",
            f"- By source: {inline_counts(v.by_source)}",
        ]
    )


def issues_section(m: WeeklyMetrics) -> str:
    t = m.top_issues
    lines = ["## Top issues", "", *share_table("Category", "Tickets", t.categories)]
    lines += ["", f"Approval reasons ({t.tickets_with_reasons} tickets raised at least one):", ""]
    lines += share_table("Reason code", "Tickets", t.approval_reasons)
    return "\n".join(lines)


def approvals_section(m: WeeklyMetrics) -> str:
    a = m.approvals
    return "\n".join(
        [
            "## Approvals",
            "",
            "| Metric | Value |",
            "|---|---|",
            f"| Auto-approved / approved / edited / rejected | "
            f"{a.auto_approved} / {a.approved} / {a.edited} / {a.rejected} |",
            f"| Waiting for a person | {a.pending} |",
            "| Approval rate (approved or auto-approved, of decided tickets) | "
            f"{pct(a.approval_rate)} |",
            f"| Auto-approval rate (of decided + waiting) | {pct(a.auto_approval_rate)} |",
            f"| Edit rate (of a person's decisions) | {pct(a.edit_rate)} |",
            f"| Rejection rate (of a person's decisions) | {pct(a.rejection_rate)} |",
            f"| Time to a person's decision, median | {duration(a.decision_time_p50_s)} |",
            f"| Time to a person's decision, p90 | {duration(a.decision_time_p90_s)} |",
        ]
    )


def delivery_section(m: WeeklyMetrics) -> str:
    d = m.delivery
    return "\n".join(
        [
            "## Reply delivery",
            "",
            f"- Replies to deliver: {d.to_send} (sent {pct(d.sent_rate)}, "
            f"failed {pct(d.failed_rate)})",
            f"- By reply status: {inline_counts(d.by_reply_status)}",
        ]
    )


def llm_section(m: WeeklyMetrics) -> str:
    lines = ["## LLM usage (real calls)", ""]
    llm = m.llm
    if llm.calls == 0:
        lines.append("No real LLM calls were logged this week.")
    else:
        lines += llm_table(llm)
    mock = m.mock_llm
    lines += [
        "",
        f"Mock-mode calls (left out of everything above): {mock.calls}, "
        f"~{mock.estimated_tokens} estimated tokens, {mock.tickets_with_calls} tickets.",
    ]
    return "\n".join(lines)


def llm_table(llm: LLMMetrics) -> list[str]:
    lines = [
        "| Metric | Value |",
        "|---|---|",
        f"| Calls (attempts, retries included) | {llm.calls} |",
        f"| Error rate / timeout rate | {pct(llm.error_rate)} / {pct(llm.timeout_rate)} |",
        f"| Fallback rate | {pct(llm.fallback_rate)} |",
        f"| Latency p50 / p95 | {ms(llm.latency_p50_ms)} / {ms(llm.latency_p95_ms)} |",
        f"| Tokens (prompt / completion) | {llm.prompt_tokens} / {llm.completion_tokens} |",
        f"| Cost | {cost_text(llm.cost_usd, llm.calls_without_cost)} |",
        f"| Cost per ticket ({llm.tickets_with_calls} tickets) | "
        f"{per_ticket_text(llm.cost_per_ticket_usd, llm.cost_per_ticket_is_lower_bound)} |",
    ]
    if llm.by_model:
        lines += [
            "",
            "| Model | Calls | Errors | Timeouts | Cost | p50 latency |",
            "|---|---|---|---|---|---|",
        ]
        lines += [
            f"| {row.model} | {row.calls} | {row.errors} | {row.timeouts} | "
            f"{cost_text(row.cost_usd, row.calls_without_cost)} | {ms(row.latency_p50_ms)} |"
            for row in llm.by_model
        ]
    return lines


def failures_section(m: WeeklyMetrics) -> str:
    f = m.failures
    lines = ["## Failed tickets", "", f"- Failed: {f.failed} ({pct(f.failure_rate)} of tickets)"]
    if f.ticket_ids:
        lines.append(f"- Ticket ids: {', '.join(f'`{ticket_id}`' for ticket_id in f.ticket_ids)}")
    return "\n".join(lines)


# --- Formatting ---------------------------------------------------------------------


def share_table(key_title: str, count_title: str, rows: list[CountShare]) -> list[str]:
    if not rows:
        return ["None."]
    lines = [f"| {key_title} | {count_title} | Share |", "|---|---|---|"]
    lines += [f"| {row.key} | {row.count} | {pct(row.share)} |" for row in rows]
    return lines


def inline_counts(values: dict[str, int]) -> str:
    return ", ".join(f"{key} {count}" for key, count in values.items()) or "none"


def cost_text(cost: float | None, without_cost: int) -> str:
    if cost is None:
        return f"unknown ({without_cost} calls without a known price)" if without_cost else "n/a"
    text = f"${cost:.4f}"
    if without_cost:
        text += f" (lower bound: {without_cost} calls without a known price)"
    return text


def per_ticket_text(cost: float | None, lower_bound: bool) -> str:
    if cost is None:
        return "unknown" if lower_bound else "n/a"
    return f"${cost:.4f}" + (" (lower bound)" if lower_bound else "")


def pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1%}"


def signed_pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:+.1%}"


def signed(value: int) -> str:
    return f"{value:+d}"


def ms(value: float | None) -> str:
    return "n/a" if value is None else f"{value:,.0f} ms"


def duration(seconds: float | None) -> str:
    if seconds is None:
        return "n/a"
    if seconds < 90:
        return f"{seconds:.0f} s"
    if seconds < 90 * 60:
        return f"{seconds / 60:.1f} min"
    return f"{seconds / 3600:.1f} h"
