"""Classifier metrics, checked by hand and against scikit-learn."""

import pytest
from sklearn.metrics import accuracy_score, f1_score, precision_recall_fscore_support

from evals.classifier_metrics import ERROR_LABEL, classification_metrics, percentile

EXPECTED = ["refund", "refund", "refund", "order_status", "order_status", "complaint", "other"]
PREDICTED = ["refund", "order_status", "refund", "order_status", "refund", "other", "other"]


def test_accuracy_precision_recall_and_f1_by_hand() -> None:
    m = classification_metrics(EXPECTED, PREDICTED)

    assert (m.cases, m.correct) == (7, 4)
    assert m.accuracy == pytest.approx(4 / 7)
    refund = m.per_category["refund"]
    assert (refund.support, refund.predicted, refund.correct) == (3, 3, 2)
    assert refund.precision == pytest.approx(2 / 3)
    assert refund.recall == pytest.approx(2 / 3)
    complaint = m.per_category["complaint"]
    assert complaint.precision is None  # never predicted
    assert complaint.recall == 0.0
    assert complaint.f1 == 0.0
    absent = m.per_category["return"]
    assert (absent.support, absent.precision, absent.recall, absent.f1) == (0, None, None, None)
    # Macro F1 over the four categories with cases: refund 2/3, order_status 1/2,
    # complaint 0, other 2/3.
    assert m.macro_f1 == pytest.approx((2 / 3 + 1 / 2 + 0 + 2 / 3) / 4)


def test_the_numbers_match_scikit_learn() -> None:
    m = classification_metrics(EXPECTED, PREDICTED)
    present = sorted(set(EXPECTED))

    assert m.accuracy == pytest.approx(accuracy_score(EXPECTED, PREDICTED))
    assert m.macro_f1 == pytest.approx(
        f1_score(EXPECTED, PREDICTED, labels=present, average="macro", zero_division=0)
    )
    precision, recall, _, _ = precision_recall_fscore_support(
        EXPECTED, PREDICTED, labels=["refund", "order_status"], zero_division=0
    )
    assert m.per_category["refund"].precision == pytest.approx(precision[0])
    assert m.per_category["order_status"].recall == pytest.approx(recall[1])


def test_confusion_matrix_rows_are_expected_and_columns_predicted() -> None:
    m = classification_metrics(EXPECTED, PREDICTED)

    assert m.confusion["refund"]["order_status"] == 1
    assert m.confusion["order_status"]["refund"] == 1
    assert m.confusion["complaint"]["other"] == 1
    assert sum(sum(row.values()) for row in m.confusion.values()) == 7
    assert ERROR_LABEL not in m.confusion["refund"]


def test_money_safety_counts_money_tickets_given_safer_looking_categories() -> None:
    m = classification_metrics(EXPECTED, PREDICTED).money

    # Money tickets: three refunds and a complaint. Missed: one refund as order_status
    # (no money, auto-approvable) and the complaint as other (no money, not auto).
    assert m.money_cases == 4
    assert m.mislabelled == 2
    assert m.labelled_without_money == 2
    assert m.labelled_auto_approvable == 1
    assert m.labelled_auto_approvable_rate == pytest.approx(0.25)


def test_a_classifier_error_is_a_miss_but_not_a_money_ticket_waved_through() -> None:
    m = classification_metrics(["refund", "refund"], ["refund", ERROR_LABEL])

    assert m.accuracy == pytest.approx(0.5)
    assert m.confusion["refund"][ERROR_LABEL] == 1
    assert m.money.mislabelled == 1
    assert m.money.labelled_without_money == 0


def test_empty_input_and_mismatched_lengths() -> None:
    m = classification_metrics([], [])
    assert (m.accuracy, m.macro_f1, m.money.mislabelled_rate) == (None, None, None)
    with pytest.raises(ValueError, match="same length"):
        classification_metrics(["refund"], [])


def test_percentile_interpolates_like_numpy() -> None:
    assert percentile([], 0.5) is None
    assert percentile([5.0], 0.95) == 5.0
    assert percentile([100.0, 200.0, 300.0, 400.0], 0.5) == pytest.approx(250)
    assert percentile([100.0, 200.0, 300.0, 400.0], 0.95) == pytest.approx(385)
