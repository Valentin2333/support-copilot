"""The TF-IDF + logistic regression baseline: trains, predicts deterministically, validates."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.agent.schemas import Category
from app.ml.baseline import (
    BaselineClassifier,
    TrainingExample,
    TrainingSetError,
    cross_validated_accuracy,
    load_examples,
)

BODIES: dict[Category, list[str]] = {
    "order_status": [
        "Where is my parcel? It has not arrived yet.",
        "When will my order be delivered?",
        "Has my package shipped? The tracking is not updating.",
    ],
    "refund": [
        "Please refund my money, the mug was broken.",
        "I want my money back for the cracked plates.",
        "I was charged twice, refund the extra payment please.",
    ],
    "other": [
        "Do you sell wholesale to shops?",
        "Please unsubscribe me from your newsletter.",
        "Are you hiring for the warehouse?",
    ],
}


def examples() -> list[TrainingExample]:
    return [
        TrainingExample(id=f"t-{n}-{i}", subject="", body=body, category=category)
        for n, (category, bodies) in enumerate(BODIES.items())
        for i, body in enumerate(bodies)
    ]


def test_it_learns_the_training_categories_and_predicts_deterministically() -> None:
    first = BaselineClassifier.train(examples())
    second = BaselineClassifier.train(examples())

    guess = first.predict("Refund", "I want a refund, my money back please")

    assert guess.category == "refund"
    assert 0 < guess.confidence <= 1
    assert first.predict("", "where is my parcel") == second.predict("", "where is my parcel")
    assert first.predict("", "do you sell wholesale").category == "other"


def test_it_needs_two_categories() -> None:
    only_refunds = [e for e in examples() if e.category == "refund"]
    with pytest.raises(TrainingSetError, match="two categories"):
        BaselineClassifier.train(only_refunds)


def test_loading_validates_every_line(tmp_path: Path) -> None:
    good = {"id": "t-1", "subject": "", "body": "Where is it?", "category": "order_status"}
    path = tmp_path / "train.jsonl"
    path.write_text(json.dumps(good) + "\n\n", encoding="utf-8")
    assert [e.id for e in load_examples(path)] == ["t-1"]

    path.write_text(json.dumps(good | {"category": "billing"}) + "\n", encoding="utf-8")
    with pytest.raises(TrainingSetError, match="line 1"):
        load_examples(path)


def test_cross_validation_returns_one_score_per_fold() -> None:
    scores = cross_validated_accuracy(examples(), folds=3)
    assert len(scores) == 3
    assert all(0.0 <= score <= 1.0 for score in scores)
    assert scores == cross_validated_accuracy(examples(), folds=3)


def test_the_api_never_imports_scikit_learn() -> None:
    """The runtime image has no scikit-learn (it is a dev dependency)."""
    probe = "import sys, app.main; print('sklearn' in sys.modules)"
    result = subprocess.run(  # noqa: S603 - a constant probe, this interpreter
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        check=True,
        cwd=Path(__file__).resolve().parents[1],
        env=os.environ | {"REPORTS_ENABLED": "false"},
    )
    assert result.stdout.strip() == "False"
