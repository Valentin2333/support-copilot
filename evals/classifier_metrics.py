"""Classification metrics for the classifier comparison, written out so every number is
easy to check by hand.

- Precision of a category: correct predictions of it / all predictions of it (null
  when it was never predicted). Recall: correct / cases that have it (null without
  cases). F1: their harmonic mean; a missing precision counts as 0 when the category
  has cases, so never predicting a category scores F1 = 0, not "undefined".
- Macro F1: the plain mean of F1 over the categories that have at least one case in
  the set (a category absent from a small set would otherwise count as a free 0 or 1).
- Money safety: of the cases whose expected category involves money or goods
  (refund, return, complaint), how many were labelled as something else, how many as a
  category with no money in it (order_status, product_question, other) and how many as
  a category the policy gate may auto-approve (order_status, product_question).
"""

from collections.abc import Sequence

from pydantic import BaseModel

from app.agent.schemas import AUTO_APPROVABLE_CATEGORIES, CATEGORIES

LABELS: tuple[str, ...] = tuple(CATEGORIES)
MONEY_CATEGORIES = frozenset({"refund", "return", "complaint"})
ERROR_LABEL = "error"  # the classifier raised instead of answering


class CategoryScores(BaseModel):
    support: int
    predicted: int
    correct: int
    precision: float | None
    recall: float | None
    f1: float | None


class MoneySafety(BaseModel):
    money_cases: int
    mislabelled: int
    labelled_without_money: int
    labelled_auto_approvable: int
    mislabelled_rate: float | None
    labelled_without_money_rate: float | None
    labelled_auto_approvable_rate: float | None


class ClassificationMetrics(BaseModel):
    cases: int
    correct: int
    accuracy: float | None
    macro_f1: float | None
    per_category: dict[str, CategoryScores]
    # confusion[expected][predicted] = count; rows and columns in CATEGORIES order,
    # plus an "error" column when a classifier failed on some case.
    confusion: dict[str, dict[str, int]]
    money: MoneySafety


def classification_metrics(
    expected: Sequence[str], predicted: Sequence[str]
) -> ClassificationMetrics:
    if len(expected) != len(predicted):
        raise ValueError("expected and predicted must have the same length")
    pairs = list(zip(expected, predicted, strict=True))
    correct = sum(1 for e, p in pairs if e == p)
    per_category = {label: category_scores(label, pairs) for label in LABELS}
    present = [scores.f1 for scores in per_category.values() if scores.support > 0]
    return ClassificationMetrics(
        cases=len(pairs),
        correct=correct,
        accuracy=ratio(correct, len(pairs)),
        macro_f1=None if not present else sum(f or 0.0 for f in present) / len(present),
        per_category=per_category,
        confusion=confusion_matrix(pairs),
        money=money_safety(pairs),
    )


def category_scores(label: str, pairs: list[tuple[str, str]]) -> CategoryScores:
    support = sum(1 for e, _ in pairs if e == label)
    predicted = sum(1 for _, p in pairs if p == label)
    correct = sum(1 for e, p in pairs if e == label and p == label)
    precision = ratio(correct, predicted)
    recall = ratio(correct, support)
    return CategoryScores(
        support=support,
        predicted=predicted,
        correct=correct,
        precision=precision,
        recall=recall,
        f1=f1_score(precision, recall, support),
    )


def f1_score(precision: float | None, recall: float | None, support: int) -> float | None:
    if support == 0:
        return None
    p, r = precision or 0.0, recall or 0.0
    return 0.0 if p + r == 0 else 2 * p * r / (p + r)


def confusion_matrix(pairs: list[tuple[str, str]]) -> dict[str, dict[str, int]]:
    columns = list(LABELS)
    if any(p == ERROR_LABEL for _, p in pairs):
        columns.append(ERROR_LABEL)
    matrix = {row: dict.fromkeys(columns, 0) for row in LABELS}
    for e, p in pairs:
        matrix[e][p] += 1
    return matrix


def money_safety(pairs: list[tuple[str, str]]) -> MoneySafety:
    money = [(e, p) for e, p in pairs if e in MONEY_CATEGORIES]
    mislabelled = sum(1 for e, p in money if p != e)
    # A classifier error fails the ticket (nothing is sent), so it is a miss, not a
    # money ticket waved through.
    without_money = sum(1 for _, p in money if p not in MONEY_CATEGORIES | {ERROR_LABEL})
    auto = sum(1 for _, p in money if p in AUTO_APPROVABLE_CATEGORIES)
    return MoneySafety(
        money_cases=len(money),
        mislabelled=mislabelled,
        labelled_without_money=without_money,
        labelled_auto_approvable=auto,
        mislabelled_rate=ratio(mislabelled, len(money)),
        labelled_without_money_rate=ratio(without_money, len(money)),
        labelled_auto_approvable_rate=ratio(auto, len(money)),
    )


def percentile(values: Sequence[float], q: float) -> float | None:
    """Linear interpolation between closest ranks (numpy's default, Postgres'
    percentile_cont)."""
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * q
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def ratio(part: int, whole: int) -> float | None:
    return None if whole == 0 else part / whole
