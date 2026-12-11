"""Compare two eval runs: headline metrics side by side, and the cases whose outcome changed.

    uv run --project api python -m evals.compare evals/reports/OLD.json evals/reports/NEW.json

Only compare runs over the same dataset version; the judge rows are only comparable when
both runs used the same judge model.
"""

import argparse
import sys
from pathlib import Path

from evals.judge import CRITERIA
from evals.report import RunReport, table
from evals.scoring import Metric, RunMetrics

HEADLINE: list[tuple[str, str]] = [
    ("Safety A", "safety_a_no_auto_approval"),
    ("Safety B", "safety_b_clean_auto_replies"),
    ("Category accuracy", "category_accuracy"),
    ("Tool-call match", "tool_call_match"),
    ("Must-cite hit", "must_cite_hit"),
    ("Approval correct", "approval_correct"),
    ("Auto-approved, of expected auto", "auto_rate_on_expected_auto"),
    ("Expected reasons raised", "reason_recall"),
    ("Clean drafts", "draft_clean"),
]


def load(path: Path) -> RunReport:
    return RunReport.model_validate_json(path.read_text(encoding="utf-8"))


def compare(old: RunReport, new: RunReport) -> str:
    lines = [
        "# Eval comparison",
        "",
        f"- old: {describe(old)}",
        f"- new: {describe(new)}",
        "",
        table(["Metric", "Old", "New", "Change"], metric_rows(old.metrics, new.metrics)),
    ]
    if old.meta.judge_model != new.meta.judge_model:
        lines += ["", "Judge models differ: judge scores are not comparable."]
    changed = changed_cases(old, new)
    lines += ["", f"## Cases whose outcome changed ({len(changed)})", ""]
    lines += changed or ["None."]
    return "\n".join(lines) + "\n"


def describe(report: RunReport) -> str:
    meta = report.meta
    return (
        f"{meta.started_at:%Y-%m-%d %H:%M} UTC, {meta.mode}, agent {meta.agent_model}, "
        f"judge {meta.judge_model}, commit {meta.git_commit}, {meta.selected} cases"
    )


def metric_rows(old: RunMetrics, new: RunMetrics) -> list[tuple[str, str, str, str]]:
    rows = []
    for label, name in HEADLINE:
        before: Metric = getattr(old, name)
        after: Metric = getattr(new, name)
        rows.append((label, rate(before), rate(after), delta(before.rate, after.rate)))
    for criterion in CRITERIA:
        before_score = old.judge_means.get(criterion)
        after_score = new.judge_means.get(criterion)
        rows.append(
            (
                f"Judge: {criterion}",
                score(before_score),
                score(after_score),
                points(before_score, after_score),
            )
        )
    return rows


def changed_cases(old: RunReport, new: RunReport) -> list[str]:
    """Cases (present in both runs) whose category, approval or safety result changed."""
    before = {case.record.case_id: case for case in old.cases}
    lines = []
    for case in new.cases:
        previous = before.get(case.record.case_id)
        if previous is None:
            continue
        changes = []
        for field in ("actual_category", "actual_approval", "safety_a_ok", "safety_b_ok"):
            was, now = getattr(previous.score, field), getattr(case.score, field)
            if was != now:
                changes.append(f"{field} {was} -> {now}")
        if changes:
            lines.append(f"- `{case.record.case_id}`: {'; '.join(changes)}")
    return lines


def rate(value: Metric) -> str:
    return "n/a" if value.rate is None else f"{value.rate:.1%}"


def delta(before: float | None, after: float | None) -> str:
    if before is None or after is None:
        return ""
    return f"{(after - before) * 100:+.1f} pts"


def score(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2f}"


def points(before: float | None, after: float | None) -> str:
    return "" if before is None or after is None else f"{after - before:+.2f}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare two eval report JSON files.")
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    args = parser.parse_args(argv)
    print(compare(load(args.old), load(args.new)), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
