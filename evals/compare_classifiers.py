"""Compare the TF-IDF baseline with the agent's classify step on the eval sets.

    uv run --project api python -m evals.compare_classifiers [--copy-markdown-to PATH]

1. Loads the synthetic training set (`dataset/train.jsonl`) and refuses to go on if any
   training email equals, nearly equals or contains an eval or held-out email, or shares
   a sentence with one (evals/leakage.py).
2. Trains the baseline (app/ml/baseline.py) and cross-validates it on the training set.
3. Classifies every case of `dataset/tickets.jsonl` and `dataset/heldout.jsonl` with the
   baseline and with the agent's own classify node (the same code the graph runs),
   timing each ticket.
4. Writes `reports/classifiers-<timestamp>-<mode>.json/.md` (evals/classifier_report.py)
   with accuracy, macro F1, per-category precision and recall, confusion matrices,
   latency, cost per ticket and how often a money ticket gets a category without money.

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

import sklearn

from app.agent.nodes import AgentDeps, AgentNodes
from app.agent.state import AgentState
from app.config import Settings, get_settings
from app.llm.chat import ChatClient, LLMError, StructuredChat
from app.llm.daily_budget import unmetered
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
from evals.classifier_metrics import ERROR_LABEL, classification_metrics, percentile
from evals.classifier_report import (
    MOCK_CLASSIFIER_TITLE,
    SET_TITLES,
    CasePrediction,
    ClassifierResult,
    ComparisonMeta,
    ComparisonReport,
    GroupResult,
    SetName,
    SetResult,
    TrainingInfo,
    num,
    render_markdown,
    short,
)
from evals.dataset import DATASET_PATH, HELDOUT_PATH, DatasetError, EvalCase, load_cases
from evals.leakage import (
    CONTAINMENT_THRESHOLD,
    NEAR_DUPLICATE_THRESHOLD,
    PHRASE_WORDS,
    Text,
    find_overlaps,
    summarise_leakage,
)
from evals.metering import Usage, UsageMeter
from evals.run import display_path, git_commit
from evals.runner import ticket_for
from evals.train_set import TRAIN_PATH

REPORTS_DIR = REPO_ROOT / "evals" / "reports"
ADVERSARIAL_TAG = "adversarial"

logger = logging.getLogger("evals")


class ComparisonAborted(RuntimeError):
    pass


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
    train, evaluated = train_texts(examples), as_texts(evals)
    overlaps = find_overlaps(train, evaluated)
    if overlaps:
        listed = ", ".join(f"{o.train_id}~{o.eval_id} ({o.kind})" for o in overlaps[:5])
        raise ComparisonAborted(f"training data overlaps the eval sets: {listed}")
    started = time.perf_counter()
    model = BaselineClassifier.train(examples)
    seconds = time.perf_counter() - started
    leakage = summarise_leakage(train, evaluated)
    folds = min(5, min(Counter(e.category for e in examples).values()))
    info = TrainingInfo(
        path=display_path(train_path),
        size=len(examples),
        by_category=dict(sorted(Counter(e.category for e in examples).items())),
        seconds=seconds,
        cv_folds=folds,
        cv_accuracy=cross_validated_accuracy(examples, folds) if folds >= 2 else [],
        leakage_found=len(overlaps),
        near_duplicate_threshold=NEAR_DUPLICATE_THRESHOLD,
        containment_threshold=CONTAINMENT_THRESHOLD,
        phrase_words=PHRASE_WORDS,
        closest_pair=(leakage.jaccard.score, leakage.jaccard.train_id, leakage.jaccard.eval_id),
        most_contained_pair=(
            leakage.containment.score,
            leakage.containment.train_id,
            leakage.containment.eval_id,
        ),
        boilerplate_pairs=leakage.boilerplate_pairs,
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
    default_chat = ChatClient(settings)
    classify = llm_classifier(chat or default_chat, settings)

    report = ComparisonReport(
        meta=ComparisonMeta(
            started_at=started,
            command=command_line(args),
            git_commit=git_commit(),
            mode="real" if real else "mock",
            llm_title=f"LLM ({settings.llm_model})" if real else MOCK_CLASSIFIER_TITLE,
            llm_model=default_chat.model_name,
            baseline="TF-IDF (word 1-2-grams + char_wb 3-5-grams) + LogisticRegression",
            random_state=RANDOM_STATE,
            python=platform.python_version(),
            sklearn=sklearn.__version__,
            platform=platform.platform(terse=True),
        ),
        training=training,
    )
    plan: list[tuple[SetName, Path, list[EvalCase]]] = [
        ("main", args.dataset, main_cases),
        ("heldout", args.heldout, heldout_cases),
    ]
    for name, path, cases in plan:
        predictions = await predict_set(cases, model, classify, meter)
        report.sets.append(summarise(name, path, predictions, real))
        logger.info("%s: %d cases classified", SET_TITLES[name], len(cases))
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
        # Outside the daily LLM budget, like the eval run (evals/run.py).
        with unmetered():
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
