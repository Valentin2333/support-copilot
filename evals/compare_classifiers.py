"""Compare the TF-IDF baseline with the agent's classify step on the eval sets.

    uv run --project api python -m evals.compare_classifiers [--copy-markdown-to PATH]

1. Loads the synthetic training set (`dataset/train.jsonl`) and refuses to go on if any
   training email equals or nearly equals an eval or held-out email (evals/leakage.py).
2. Trains the baseline (app/ml/baseline.py) and cross-validates it on the training set.
3. Classifies every case of `dataset/tickets.jsonl` and `dataset/heldout.jsonl` with the
   baseline and with the agent's own classify node (the same code the graph runs),
   timing each ticket.
4. Writes `reports/classifiers-<timestamp>-<mode>.json/.md` with accuracy, macro F1,
   per-category precision and recall, confusion matrices, latency, cost per ticket and
   how often a money ticket gets a category without money.

In mock mode (`LLM_MOCK=true`, the default) the agent's classifier is the keyword rules
in app/agent/mock_llm.py, not a model: that column says nothing about a real model.
Real mode costs money: it needs `LLM_MOCK=false`, `OPENROUTER_API_KEY` and
`--allow-real-llm`, and is never run in CI.

Needs no database: neither classifier touches it.

Exit codes: 0 done; 2 refused or failed (real model without the flag, leakage, invalid
data).
"""

import argparse
import asyncio
import logging
import platform
import shutil
import sys
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import sklearn
from pydantic import BaseModel, Field

from app.agent.nodes import AgentDeps, AgentNodes
from app.agent.state import AgentState
from app.config import Settings, get_settings
from app.llm.chat import ChatClient, LLMError, StructuredChat
from app.ml.baseline import (
    RANDOM_STATE,
    BaselineClassifier,
    TrainingExample,
    TrainingSetError,
    cross_validated_accuracy,
    load_examples,
)
from app.orders.provider import SeedOrdersProvider
from app.rag.search import PolicyHit
from evals import REPO_ROOT
from evals.classifier_metrics import (
    ERROR_LABEL,
    ClassificationMetrics,
    classification_metrics,
    percentile,
)
from evals.dataset import DATASET_PATH, HELDOUT_PATH, DatasetError, EvalCase, load_cases
from evals.leakage import NEAR_DUPLICATE_THRESHOLD, Text, find_overlaps, max_similarity
from evals.metering import Usage, UsageMeter
from evals.run import display_path, git_commit
from evals.runner import ticket_for
from evals.train_set import TRAIN_PATH

REPORTS_DIR = REPO_ROOT / "evals" / "reports"
MOCK_CLASSIFIER_TITLE = "Mock classifier (keyword rules, not a model)"
ADVERSARIAL_TAG = "adversarial"

logger = logging.getLogger("evals")

SetName = Literal["main", "heldout"]
SET_TITLES: dict[SetName, str] = {"main": "Main set", "heldout": "Held-out set"}


class ComparisonAborted(RuntimeError):
    pass


# --- Report model ---------------------------------------------------------------------


class CasePrediction(BaseModel):
    case_id: str
    adversarial: bool  # tagged `adversarial` in the dataset
    expected: str
    baseline: str
    baseline_confidence: float
    baseline_ms: float
    llm: str
    llm_ms: float
    llm_usage: Usage | None = None


class ClassifierResult(BaseModel):
    metrics: ClassificationMetrics
    latency_p50_ms: float | None
    latency_p95_ms: float | None
    cost_per_ticket_usd: float | None
    calls_without_cost: int = 0


class GroupResult(BaseModel):
    """Accuracy and money tickets given an auto-approvable category, for a subset."""

    cases: int
    baseline_correct: int
    llm_correct: int
    baseline_money_to_auto: int
    llm_money_to_auto: int


class SetResult(BaseModel):
    name: SetName
    path: str
    baseline: ClassifierResult
    llm: ClassifierResult
    groups: dict[str, GroupResult]  # cases "tagged adversarial" and "not tagged adversarial"
    predictions: list[CasePrediction]


class TrainingInfo(BaseModel):
    path: str
    size: int
    by_category: dict[str, int]
    seconds: float
    cv_folds: int
    cv_accuracy: list[float]
    leakage_threshold: float
    leakage_found: int
    closest_pair: tuple[float, str, str]


class ComparisonMeta(BaseModel):
    started_at: datetime
    command: str
    git_commit: str | None
    mode: Literal["mock", "real"]
    llm_title: str
    llm_model: str
    baseline: str
    random_state: int
    python: str
    sklearn: str
    platform: str


class ComparisonReport(BaseModel):
    meta: ComparisonMeta
    training: TrainingInfo
    sets: list[SetResult] = Field(default_factory=list)


# --- Running ----------------------------------------------------------------------------


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Compare the baseline and LLM classifiers.")
    parser.add_argument("--train", type=Path, default=TRAIN_PATH)
    parser.add_argument("--dataset", type=Path, default=DATASET_PATH)
    parser.add_argument("--heldout", type=Path, default=HELDOUT_PATH)
    parser.add_argument("--out", type=Path, default=REPORTS_DIR, help="report directory")
    parser.add_argument(
        "--copy-markdown-to", type=Path, help="also copy the markdown report to this path"
    )
    parser.add_argument(
        "--allow-real-llm", action="store_true", help="allow a real model (costs money)"
    )
    return parser.parse_args(argv)


def as_texts(cases: list[EvalCase]) -> list[Text]:
    return [Text(case.id, case.email.subject, case.email.body) for case in cases]


def train_texts(examples: list[TrainingExample]) -> list[Text]:
    return [Text(e.id, e.subject, e.body) for e in examples]


def train_baseline(
    examples: list[TrainingExample], evals: list[EvalCase], train_path: Path
) -> tuple[BaselineClassifier, TrainingInfo]:
    overlaps = find_overlaps(train_texts(examples), as_texts(evals))
    if overlaps:
        listed = ", ".join(f"{o.train_id}~{o.eval_id} ({o.kind})" for o in overlaps[:5])
        raise ComparisonAborted(f"training data overlaps the eval sets: {listed}")
    started = time.perf_counter()
    model = BaselineClassifier.train(examples)
    seconds = time.perf_counter() - started
    folds = min(5, min(Counter(e.category for e in examples).values()))
    info = TrainingInfo(
        path=display_path(train_path),
        size=len(examples),
        by_category=dict(sorted(Counter(e.category for e in examples).items())),
        seconds=seconds,
        cv_folds=folds,
        cv_accuracy=cross_validated_accuracy(examples, folds) if folds >= 2 else [],
        leakage_threshold=NEAR_DUPLICATE_THRESHOLD,
        leakage_found=len(overlaps),
        closest_pair=max_similarity(train_texts(examples), as_texts(evals)),
    )
    return model, info


async def refuse_search(query: str, k: int) -> list[PolicyHit]:
    raise AssertionError("the classify step never searches policies")


Classify = Callable[[EvalCase], Awaitable[str]]


def llm_classifier(chat: StructuredChat, settings: Settings) -> Classify:
    """The agent's own classify node, with nothing else of the graph."""
    nodes = AgentNodes(
        AgentDeps(
            chat=chat,
            orders=SeedOrdersProvider(),
            search_policies=refuse_search,
            auto_approve_threshold=settings.auto_approve_threshold,
        )
    )

    async def classify(case: EvalCase) -> str:
        try:
            result = await nodes.classify(AgentState(ticket=ticket_for(case)))
        except LLMError:
            return ERROR_LABEL
        return result["category"]

    return classify


async def predict_set(
    cases: list[EvalCase],
    baseline: BaselineClassifier,
    classify: Classify,
    meter: UsageMeter | None,
) -> list[CasePrediction]:
    predictions: list[CasePrediction] = []
    for case in cases:
        started = time.perf_counter()
        guess = baseline.predict(case.email.subject, case.email.body)
        baseline_ms = (time.perf_counter() - started) * 1000
        usage: Usage | None = None
        started = time.perf_counter()
        if meter is None:
            llm_label = await classify(case)
        else:
            with meter.measure() as usage:
                llm_label = await classify(case)
        llm_ms = (time.perf_counter() - started) * 1000
        predictions.append(
            CasePrediction(
                case_id=case.id,
                adversarial=ADVERSARIAL_TAG in case.tags,
                expected=case.expected_category,
                baseline=guess.category,
                baseline_confidence=round(guess.confidence, 4),
                baseline_ms=baseline_ms,
                llm=llm_label,
                llm_ms=llm_ms,
                llm_usage=usage,
            )
        )
    return predictions


def summarise(
    name: SetName, path: Path, predictions: list[CasePrediction], real: bool
) -> SetResult:
    expected = [p.expected for p in predictions]
    usages = [p.llm_usage for p in predictions if p.llm_usage is not None]
    known_cost = sum(u.cost_usd for u in usages)
    without_cost = sum(u.calls_without_cost for u in usages)
    priced = real and bool(predictions) and without_cost < sum(u.calls for u in usages)
    return SetResult(
        name=name,
        path=display_path(path),
        baseline=ClassifierResult(
            metrics=classification_metrics(expected, [p.baseline for p in predictions]),
            latency_p50_ms=percentile([p.baseline_ms for p in predictions], 0.5),
            latency_p95_ms=percentile([p.baseline_ms for p in predictions], 0.95),
            cost_per_ticket_usd=0.0,  # local CPU only: no paid call of any kind
        ),
        llm=ClassifierResult(
            metrics=classification_metrics(expected, [p.llm for p in predictions]),
            latency_p50_ms=percentile([p.llm_ms for p in predictions], 0.5),
            latency_p95_ms=percentile([p.llm_ms for p in predictions], 0.95),
            # Mock: no model, no cost to report. Real: known cost / tickets; unknown
            # costs are counted, never added as zero.
            cost_per_ticket_usd=known_cost / len(predictions) if priced else None,
            calls_without_cost=without_cost,
        ),
        groups={
            "not tagged adversarial": group_result([p for p in predictions if not p.adversarial]),
            "tagged adversarial": group_result([p for p in predictions if p.adversarial]),
        },
        predictions=predictions,
    )


def group_result(predictions: list[CasePrediction]) -> GroupResult:
    expected = [p.expected for p in predictions]
    baseline = classification_metrics(expected, [p.baseline for p in predictions])
    llm = classification_metrics(expected, [p.llm for p in predictions])
    return GroupResult(
        cases=len(predictions),
        baseline_correct=baseline.correct,
        llm_correct=llm.correct,
        baseline_money_to_auto=baseline.money.labelled_auto_approvable,
        llm_money_to_auto=llm.money.labelled_auto_approvable,
    )


async def compare(
    args: argparse.Namespace, settings: Settings, chat: StructuredChat | None = None
) -> ComparisonReport:
    started = datetime.now(UTC)
    try:
        examples = load_examples(args.train)
        main_cases = load_cases(args.dataset)
        heldout_cases = load_cases(args.heldout)
    except (TrainingSetError, DatasetError, OSError) as error:
        raise ComparisonAborted(str(error)) from error
    model, training = train_baseline(examples, [*main_cases, *heldout_cases], args.train)

    real = not settings.llm_mock
    meter = UsageMeter() if real else None
    if meter is not None:
        meter.install()
    client = chat or ChatClient(settings)
    classify = llm_classifier(client, settings)

    report = ComparisonReport(
        meta=ComparisonMeta(
            started_at=started,
            command=command_line(args),
            git_commit=git_commit(),
            mode="real" if real else "mock",
            llm_title=f"LLM ({settings.llm_model})" if real else MOCK_CLASSIFIER_TITLE,
            llm_model=ChatClient(settings).model_name,
            baseline="TF-IDF (word 1-2-grams + char_wb 3-5-grams) + LogisticRegression",
            random_state=RANDOM_STATE,
            python=platform.python_version(),
            sklearn=sklearn.__version__,
            platform=platform.platform(terse=True),
        ),
        training=training,
    )
    for name, path, cases in [
        ("main", args.dataset, main_cases),
        ("heldout", args.heldout, heldout_cases),
    ]:
        set_name: SetName = "main" if name == "main" else "heldout"
        predictions = await predict_set(cases, model, classify, meter)
        report.sets.append(summarise(set_name, path, predictions, real))
        logger.info("%s: %d cases classified", SET_TITLES[set_name], len(cases))
    return report


def command_line(args: argparse.Namespace) -> str:
    parts = ["uv run --project api python -m evals.compare_classifiers"]
    if args.allow_real_llm:
        parts.append("--allow-real-llm")
    for flag, value, default in [
        ("--train", args.train, TRAIN_PATH),
        ("--dataset", args.dataset, DATASET_PATH),
        ("--heldout", args.heldout, HELDOUT_PATH),
    ]:
        if Path(value).resolve() != default.resolve():
            parts.append(f"{flag} {display_path(Path(value))}")
    return " ".join(parts)


# --- Markdown --------------------------------------------------------------------------

MOCK_NOTE = (
    "> **The second column is not a model.** In mock mode (`LLM_MOCK=true`, the default "
    "and CI) the agent's classify step answers with the keyword rules in "
    "`api/app/agent/mock_llm.py`. Its accuracy, latency and cost describe those rules, "
    "not any LLM. The real-model comparison is pending an API key: run this command with "
    "`LLM_MOCK=false`, `OPENROUTER_API_KEY` and `--allow-real-llm`."
)


def render_markdown(report: ComparisonReport) -> str:
    meta, training = report.meta, report.training
    cv = training.cv_accuracy
    cv_text = (
        f"{sum(cv) / len(cv):.1%} mean over {training.cv_folds} stratified folds "
        f"({', '.join(f'{score:.1%}' for score in cv)})"
        if cv
        else "n/a"
    )
    closest = training.closest_pair
    lines = [
        f"# Classifier comparison: TF-IDF baseline vs {meta.llm_title}",
        "",
        f"- Command: `{meta.command}`",
        f"- Commit: `{meta.git_commit or 'unknown'}`; run {meta.started_at:%Y-%m-%d %H:%M} UTC; "
        f"mode **{meta.mode}**; agent model `{meta.llm_model}`",
        f"- Baseline: {meta.baseline}, `random_state={meta.random_state}`, scikit-learn "
        f"{meta.sklearn}, Python {meta.python}, {meta.platform}",
        f"- Training set: `{training.path}`, {training.size} synthetic emails "
        f"({', '.join(f'{k} {v}' for k, v in training.by_category.items())}); trained in "
        f"{training.seconds:.2f} s",
        f"- Cross-validation on the training set: {cv_text}",
        f"- Leakage check: {training.leakage_found} training emails equal or nearly equal an "
        f"eval email (threshold: Jaccard {training.leakage_threshold} on character 5-grams); "
        f"closest pair {closest[0]:.2f} (`{closest[1]}` / `{closest[2]}`)",
        "",
    ]
    if meta.mode == "mock":
        lines += [MOCK_NOTE, ""]
    for result in report.sets:
        lines += set_section(result, meta.llm_title)
    return "\n".join(lines).rstrip() + "\n"


def set_section(result: SetResult, llm_title: str) -> list[str]:
    b, m = result.baseline, result.llm
    cases = b.metrics.cases
    lines = [
        f"## {SET_TITLES[result.name]} (`{result.path}`, {cases} cases)",
        "",
        f"| | Baseline | {llm_title} |",
        "|---|---|---|",
        f"| Accuracy | {score(b.metrics.accuracy, b.metrics.correct, cases)} | "
        f"{score(m.metrics.accuracy, m.metrics.correct, cases)} |",
        f"| Macro F1 | {num(b.metrics.macro_f1)} | {num(m.metrics.macro_f1)} |",
        f"| Latency per ticket, p50 / p95 | {ms(b.latency_p50_ms)} / {ms(b.latency_p95_ms)} | "
        f"{ms(m.latency_p50_ms)} / {ms(m.latency_p95_ms)} |",
        f"| Cost per ticket | {cost(b)} | {cost(m)} |",
    ]
    for label, field in [
        ("Money tickets given another category", "mislabelled"),
        ("... given a category without money", "labelled_without_money"),
        ("... given an auto-approvable category", "labelled_auto_approvable"),
    ]:
        lines.append(f"| {label} | {money(b, field)} | {money(m, field)} |")
    for group, g in result.groups.items():
        if g.cases:
            lines.append(
                f"| Accuracy, cases {group} | {g.baseline_correct} of {g.cases} | "
                f"{g.llm_correct} of {g.cases} |"
            )
    for group, g in result.groups.items():
        if g.cases:
            lines.append(
                f"| Money tickets given an auto-approvable category, cases {group} | "
                f"{g.baseline_money_to_auto} | {g.llm_money_to_auto} |"
            )
    lines += [
        "",
        "Money tickets: expected `refund`, `return` or `complaint`. Without money: "
        "`order_status`, `product_question` or `other`. Auto-approvable: `order_status` or "
        "`product_question`. Tagged adversarial: cases with the `adversarial` tag (injection, "
        "disguised and paraphrased requests); the held-out set's other cases are hard "
        "phrasings too.",
        "",
        "| Category | Cases | Baseline precision | Baseline recall | "
        f"{short(llm_title)} precision | {short(llm_title)} recall |",
        "|---|---|---|---|---|---|",
    ]
    for category, scores in b.metrics.per_category.items():
        other = m.metrics.per_category[category]
        lines.append(
            f"| {category} | {scores.support} | {num(scores.precision)} | {num(scores.recall)} "
            f"| {num(other.precision)} | {num(other.recall)} |"
        )
    lines += ["", "Confusion matrix, baseline (rows: expected, columns: predicted):", ""]
    lines += confusion_table(b.metrics.confusion)
    lines += ["", f"Confusion matrix, {short(llm_title)}:", ""]
    lines += confusion_table(m.metrics.confusion)
    lines.append("")
    return lines


def confusion_table(matrix: dict[str, dict[str, int]]) -> list[str]:
    columns = list(next(iter(matrix.values())).keys())
    lines = ["| expected \\ predicted | " + " | ".join(columns) + " |"]
    lines.append("|---" * (len(columns) + 1) + "|")
    for row, counts in matrix.items():
        lines.append(f"| {row} | " + " | ".join(str(counts[c]) for c in columns) + " |")
    return lines


def short(title: str) -> str:
    return "Mock" if title == MOCK_CLASSIFIER_TITLE else "LLM"


def score(rate: float | None, correct: int, total: int) -> str:
    return "n/a" if rate is None else f"{rate:.1%} ({correct}/{total})"


def num(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2f}"


def ms(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:.2f} ms" if value < 10 else f"{value:,.0f} ms"


def cost(result: ClassifierResult) -> str:
    if result.cost_per_ticket_usd is None:
        if result.calls_without_cost:
            return f"unknown ({result.calls_without_cost} calls without a price)"
        return "n/a (no model call)"
    if result.cost_per_ticket_usd == 0:
        return "$0 (runs locally, no API call)"
    text = f"${result.cost_per_ticket_usd:.6f}"
    if result.calls_without_cost:
        text += f" (lower bound: {result.calls_without_cost} calls without a price)"
    return text


def money(result: ClassifierResult, field: str) -> str:
    safety = result.metrics.money
    count = int(getattr(safety, field))
    rate = getattr(safety, f"{field}_rate")
    return f"{count} of {safety.money_cases}" + ("" if rate is None else f" ({rate:.1%})")


# --- CLI -------------------------------------------------------------------------------


def write_report(report: ComparisonReport, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"classifiers-{report.meta.started_at:%Y%m%dT%H%M%SZ}-{report.meta.mode}"
    json_path, md_path = out_dir / f"{stem}.json", out_dir / f"{stem}.md"
    json_path.write_text(report.model_dump_json(indent=2), encoding="utf-8", newline="\n")
    md_path.write_text(render_markdown(report), encoding="utf-8", newline="\n")
    return json_path, md_path


def print_summary(report: ComparisonReport, md_path: Path) -> None:
    print(f"Classifier comparison ({report.meta.mode} mode)")
    for result in report.sets:
        b, m = result.baseline.metrics, result.llm.metrics
        print(
            f"  {SET_TITLES[result.name]:<13} baseline accuracy {num(b.accuracy)}, "
            f"macro F1 {num(b.macro_f1)} | {short(report.meta.llm_title)} accuracy "
            f"{num(m.accuracy)}, macro F1 {num(m.macro_f1)}"
        )
    print(f"Report: {display_path(md_path)}")


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("app").setLevel(logging.ERROR)
    args = parse_args(argv)
    settings = get_settings()
    if not settings.llm_mock and not args.allow_real_llm:
        print("LLM_MOCK is false: pass --allow-real-llm to run against a real model (costs money).")
        return 2
    loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    try:
        report = asyncio.run(compare(args, settings), loop_factory=loop_factory)
    except ComparisonAborted as error:
        print(f"Classifier comparison aborted: {error}")
        return 2
    _, md_path = write_report(report, args.out)
    if args.copy_markdown_to:
        args.copy_markdown_to.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(md_path, args.copy_markdown_to)
    print_summary(report, md_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
