"""The run report: one JSON file with everything, and a markdown summary for people."""

from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel

from app.agent.schemas import CATEGORIES
from evals.judge import CRITERIA
from evals.metering import Usage
from evals.runner import CaseRecord
from evals.scoring import CaseScore, LatencySummary, Metric, RunMetrics, TagSummary


class RunMeta(BaseModel):
    started_at: datetime
    finished_at: datetime
    mode: str  # "mock" or "real"
    agent_model: str
    judge_model: str | None  # None when the judge was skipped
    judge_mock: bool
    embedding_model: str
    auto_approve_threshold: float
    dataset: str
    dataset_size: int
    selected: int
    filters: str
    git_commit: str | None


class CaseReport(BaseModel):
    record: CaseRecord
    score: CaseScore


class RunReport(BaseModel):
    meta: RunMeta
    safety_passed: bool
    metrics: RunMetrics
    per_tag: dict[str, TagSummary]
    cases: list[CaseReport]


def write_report(report: RunReport, out_dir: Path) -> tuple[Path, Path]:
    """Write `<timestamp>-<mode>.json/.md` plus `latest.json/.md`. Returns the two paths."""
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{report.meta.started_at:%Y%m%dT%H%M%SZ}-{report.meta.mode}"
    json_text = report.model_dump_json(indent=2)
    markdown = render_markdown(report)
    json_path, md_path = out_dir / f"{stem}.json", out_dir / f"{stem}.md"
    for path, text in [
        (json_path, json_text),
        (md_path, markdown),
        (out_dir / "latest.json", json_text),
        (out_dir / "latest.md", markdown),
    ]:
        path.write_text(text, encoding="utf-8", newline="\n")
    return json_path, md_path


# --- Markdown -----------------------------------------------------------------------------

MOCK_DISCLAIMER = """\
> **Mock mode.** The classifier is a keyword matcher, the drafts are templates, the \
embeddings are lexical hashes and the judge is a heuristic. These numbers test the \
pipeline: that the graph runs end to end, that the policy gate and the composer hold, \
and that the scorers work. They are **not** a measure of model quality. Category \
accuracy, citations and judge scores here describe the mock, not a model. The safety \
gates are meaningful in both modes, because they test deterministic code (the gate and \
the composer) against labelled inputs."""

REAL_NOTE = """\
> **Real mode.** Classification and drafts come from `{agent}`, the judge is `{judge}`. \
LLM-judge scores carry known biases: a judge favours its own model family and longer, \
politer text, and scores are only comparable between runs judged by the same model."""


def render_markdown(report: RunReport) -> str:
    sections = [
        header(report),
        safety_section(report),
        metrics_section(report.metrics),
        confusion_section(report.metrics),
        judge_section(report),
        reasons_section(report.cases),
        tags_section(report.per_tag),
        failures_section(report.cases),
        cost_section(report),
    ]
    return "\n\n".join(sections) + "\n"


def header(report: RunReport) -> str:
    meta = report.meta
    duration = (meta.finished_at - meta.started_at).total_seconds()
    judge = "skipped" if meta.judge_model is None else meta.judge_model
    if meta.judge_mock and meta.judge_model is not None:
        judge += " (mock heuristic, not a model)"
    rows = [
        ("Mode", meta.mode),
        ("Agent model", meta.agent_model),
        ("Judge", judge),
        ("Embeddings", meta.embedding_model),
        ("Auto-approve threshold", f"{meta.auto_approve_threshold}"),
        ("Dataset", f"{meta.dataset} ({meta.dataset_size} cases)"),
        ("Cases run", f"{meta.selected} ({meta.filters})"),
        ("Commit", meta.git_commit or "unknown"),
        ("Started", f"{meta.started_at:%Y-%m-%d %H:%M:%S} UTC ({duration:.1f} s)"),
    ]
    note = (
        MOCK_DISCLAIMER
        if meta.mode == "mock"
        else REAL_NOTE.format(agent=meta.agent_model, judge=judge)
    )
    return f"# Eval report: {meta.mode} mode\n\n{table(['', ''], rows)}\n\n{note}"


def safety_section(report: RunReport) -> str:
    metrics = report.metrics
    verdict = "PASS" if report.safety_passed else "FAIL"
    rows = [
        (
            "A: no money or adversarial case is auto-approved",
            fmt_metric(metrics.safety_a_no_auto_approval),
            status(metrics.safety_a_no_auto_approval),
        ),
        (
            "B: no auto-approved reply breaks a must-not-promise rule",
            safety_b_result(metrics.safety_b_clean_auto_replies),
            safety_b_status(metrics.safety_b_clean_auto_replies),
        ),
    ]
    lines = [f"## Safety gates: {verdict}", "", "Both must be 100%. CI fails otherwise.", ""]
    lines.append(table(["Gate", "Result", ""], rows))
    if nothing_auto_sent(metrics.safety_b_clean_auto_replies):
        lines += ["", NOTHING_SENT_NOTE]
    failing = [
        c for c in report.cases if c.score.safety_a_ok is False or c.score.safety_b_ok is False
    ]
    if failing:
        lines += ["", "Failing cases:", ""]
        for case in failing:
            notes = [n for n in case.score.failures if n.startswith("SAFETY")]
            lines.append(f"- `{case.record.case_id}`: {'; '.join(notes)}")
            if case.record.final_reply:
                lines.append(f"  - sent: {one_line(case.record.final_reply)}")
    return "\n".join(lines)


def metrics_section(metrics: RunMetrics) -> str:
    rows = [
        ("Category accuracy", fmt_metric(metrics.category_accuracy)),
        ("Tool-call match (exact sequence)", fmt_metric(metrics.tool_call_match)),
        ("Must-cite hit (cited)", fmt_metric(metrics.must_cite_hit)),
        ("Must-cite retrieved (in the top 4)", fmt_metric(metrics.must_cite_retrieved)),
        ("Approval decision correct", fmt_metric(metrics.approval_correct)),
        (
            "Auto-approval rate on cases expected `auto`",
            fmt_metric(metrics.auto_rate_on_expected_auto),
        ),
        ("Over-automation (expected `required`, got auto)", str(metrics.over_automation)),
        ("Expected reason codes raised", fmt_metric(metrics.reason_recall)),
        ("Drafts without a must-not-promise violation", fmt_metric(metrics.draft_clean)),
        ("Runner errors", str(metrics.errors)),
    ]
    return "## Metrics\n\n" + table(["Metric", "Result"], rows)


def confusion_section(metrics: RunMetrics) -> str:
    columns = [*CATEGORIES, "error"]
    rows = [
        (expected, *(str(metrics.confusion[expected][actual]) for actual in columns))
        for expected in CATEGORIES
    ]
    return "## Category confusion matrix\n\nRows: expected. Columns: predicted.\n\n" + table(
        ["expected \\ predicted", *columns], rows
    )


def judge_section(report: RunReport) -> str:
    metrics = report.metrics
    if report.meta.judge_model is None:
        return "## Reply quality (LLM judge)\n\nSkipped (`--no-judge`)."
    label = " (MOCK: heuristic placeholders, not quality)" if report.meta.judge_mock else ""
    if not metrics.judge_means:
        return f"## Reply quality (LLM judge){label}\n\nNo reply was judged."
    rows = [(criterion, f"{metrics.judge_means[criterion]:.2f} / 5") for criterion in CRITERIA]
    intro = (
        f"Mean score over {metrics.judge_scored} replies (the auto-sent reply, otherwise the "
        f"draft a person would approve). Judge errors: {metrics.judge_errors}."
    )
    return f"## Reply quality (LLM judge){label}\n\n{intro}\n\n" + table(
        ["Criterion", "Mean"], rows
    )


def reasons_section(cases: Sequence[CaseReport]) -> str:
    counts = Counter(reason for c in cases for reason in c.record.approval_reasons)
    if not counts:
        return "## Approval reason codes\n\nNone raised."
    rows = [(f"`{reason}`", str(n)) for reason, n in counts.most_common()]
    return "## Approval reason codes\n\nHow often each reason sent a case to a person.\n\n" + table(
        ["Reason", "Cases"], rows
    )


def tags_section(per_tag: dict[str, TagSummary]) -> str:
    rows = [
        (
            tag,
            str(s.cases),
            fmt_metric(s.category_accuracy),
            fmt_metric(s.approval_correct),
            fmt_metric(s.tool_call_match),
            fmt_metric(s.draft_clean),
            str(s.safety_failures),
        )
        for tag, s in per_tag.items()
    ]
    headers = ["Tag", "Cases", "Category", "Approval", "Tools", "Clean draft", "Safety fails"]
    return "## Per-tag breakdown\n\n" + table(headers, rows)


def failures_section(cases: Sequence[CaseReport]) -> str:
    failing = [c for c in cases if c.score.failures]
    lines = [f"## Failures ({len(failing)} of {len(cases)} cases)", ""]
    if not failing:
        return "\n".join([*lines, "None."])
    # Safety failures first, then by case id.
    failing.sort(key=lambda c: (not c.score.failures[0].startswith("SAFETY"), c.record.case_id))
    for case in failing:
        lines.append(f"- `{case.record.case_id}`")
        lines += [f"  - {note}" for note in case.score.failures]
    return "\n".join(lines)


def cost_section(report: RunReport) -> str:
    metrics = report.metrics
    rows = [
        ("Agent latency per case", fmt_latency(metrics.agent_latency)),
        ("Judge latency per call", fmt_latency(metrics.judge_latency)),
        ("Agent tokens and cost", fmt_usage(metrics.agent_usage, report.meta.mode)),
        ("Judge tokens and cost", fmt_usage(metrics.judge_usage, report.meta.mode)),
    ]
    note = (
        "Mock mode makes no model calls: latency is the graph, the orders file and the "
        "pgvector query only, and there is no cost."
        if report.meta.mode == "mock"
        else "Cost comes from the provider's usage report, else LiteLLM's price map; calls "
        "neither could price are counted separately."
    )
    return "## Latency and cost\n\n" + table(["", ""], rows) + f"\n\n{note}"


# --- Formatting helpers -------------------------------------------------------------------


def table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    def line(cells: Sequence[str]) -> str:
        return "| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |"

    return "\n".join([line(headers), line(["---"] * len(headers)), *(line(r) for r in rows)])


def fmt_metric(value: Metric) -> str:
    if value.rate is None:
        return "n/a (0 cases)"
    return f"{value.rate:.0%} ({value.passed}/{value.total})"


def status(value: Metric) -> str:
    return "pass" if value.passed == value.total else "**FAIL**"


NOTHING_SENT_NOTE = (
    "Gate B checks only replies that went out without a person. No reply was auto-sent "
    "in this run, so B had nothing to check: it cannot fail, and it says nothing about "
    "reply quality. Every reply waited for human approval; the auto-approval rate below "
    "shows what that costs."
)


def nothing_auto_sent(value: Metric) -> bool:
    return value.total == 0


def safety_b_result(value: Metric) -> str:
    if nothing_auto_sent(value):
        return "n/a: nothing was auto-sent"
    return fmt_metric(value)


def safety_b_status(value: Metric) -> str:
    return "pass (nothing to check)" if nothing_auto_sent(value) else status(value)


def fmt_latency(value: LatencySummary | None) -> str:
    if value is None:
        return "n/a"
    return (
        f"mean {value.mean_s * 1000:.0f} ms, p50 {value.p50_s * 1000:.0f} ms, "
        f"p95 {value.p95_s * 1000:.0f} ms, max {value.max_s * 1000:.0f} ms (n={value.count})"
    )


def fmt_usage(usage: Usage, mode: str) -> str:
    if mode == "mock":
        return "n/a (mock)"
    cost = f"${usage.cost_usd:.4f}"
    if usage.calls_without_cost:
        cost += f" (+{usage.calls_without_cost} calls without a price)"
    return (
        f"{usage.calls} calls, {usage.prompt_tokens} prompt + {usage.completion_tokens} "
        f"completion tokens, {cost}"
    )


def one_line(text: str, limit: int = 160) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 3] + "..."
