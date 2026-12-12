"""The classifier comparison report: its JSON model and its markdown rendering.

`evals.compare_classifiers` fills a `ComparisonReport`; this module only describes and
renders it, so the rendering can be read and tested without running the comparison.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from evals.classifier_metrics import ClassificationMetrics
from evals.metering import Usage

MOCK_CLASSIFIER_TITLE = "Mock classifier (keyword rules, not a model)"

SetName = Literal["main", "heldout"]
SET_TITLES: dict[SetName, str] = {"main": "Main set", "heldout": "Held-out set"}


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
    leakage_found: int
    near_duplicate_threshold: float  # Jaccard on character 5-grams
    containment_threshold: float  # |A & B| / min(|A|, |B|) on character 5-grams
    phrase_words: int  # length of a shared word run that counts as a copied sentence
    closest_pair: tuple[float, str, str]  # highest Jaccard: (score, train id, eval id)
    most_contained_pair: tuple[float, str, str]  # highest containment
    boilerplate_pairs: list[tuple[str, str, str]]  # (train id, eval id, excused phrase)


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
        leakage_line(training),
        "",
    ]
    if meta.mode == "mock":
        lines += [MOCK_NOTE, ""]
    for result in report.sets:
        lines += set_section(result, meta.llm_title)
    return "\n".join(lines).rstrip() + "\n"


def leakage_line(training: TrainingInfo) -> str:
    jaccard, contained = training.closest_pair, training.most_contained_pair
    excused = sorted({phrase for _, _, phrase in training.boilerplate_pairs})
    boilerplate = (
        f"; {len(training.boilerplate_pairs)} pairs share only listed boilerplate "
        f"({', '.join(f'"{phrase}"' for phrase in excused)})"
        if excused
        else ""
    )
    return (
        f"- Leakage check (`evals/leakage.py`): {training.leakage_found} training emails "
        "equal, nearly equal or contain an eval email, or share a sentence with one. "
        f"Thresholds: Jaccard {training.near_duplicate_threshold} and containment "
        f"{training.containment_threshold} on character 5-grams, any shared run of "
        f"{training.phrase_words} words outside the listed boilerplate. Closest pairs: "
        f"Jaccard {jaccard[0]:.2f} (`{jaccard[1]}` / `{jaccard[2]}`), containment "
        f"{contained[0]:.2f} (`{contained[1]}` / `{contained[2]}`){boilerplate}"
    )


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
