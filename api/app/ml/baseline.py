"""A cheap baseline ticket classifier: TF-IDF features and logistic regression.

It exists to be compared with the LLM classifier (`python -m evals.compare_classifiers`,
docs/evals/classifier-comparison.md), and could later serve as an offline sanity check
or fallback signal. It must never decide approval: the policy gate (app/agent/gate.py)
stays deterministic whatever any classifier says.

- Features: word unigrams and bigrams plus character 3-5-grams within word boundaries
  (robust to typos and inflections), both TF-IDF with sublinear term frequency.
- Model: multinomial logistic regression with balanced class weights, fixed
  `random_state`. The settings were chosen before looking at any eval result and are
  not tuned on the eval sets.
- Trained on demand from a JSONL file (`evals/dataset/train.jsonl`), in well under a
  second. Nothing is pickled or committed.

scikit-learn is a development dependency: the API never imports this module, and the
runtime image does not contain scikit-learn (docs/adr/0006-analytics-and-baseline.md).
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedKFold, cross_val_score
from sklearn.pipeline import FeatureUnion, Pipeline

from app.agent.schemas import Category

RANDOM_STATE = 7


class TrainingExample(BaseModel):
    """One labelled customer email of the training set."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    subject: str
    body: str = Field(min_length=1)
    category: Category


class TrainingSetError(ValueError):
    pass


@dataclass(frozen=True)
class Prediction:
    category: Category
    confidence: float  # the model's probability of that category


def load_examples(path: Path) -> list[TrainingExample]:
    examples: list[TrainingExample] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            examples.append(TrainingExample.model_validate(json.loads(line)))
        except (json.JSONDecodeError, ValidationError) as error:
            raise TrainingSetError(f"{path.name} line {number}: {error}") from error
    return examples


def classifier_text(subject: str, body: str) -> str:
    """What the model reads: the same subject and body the LLM classifier gets."""
    return f"{subject}\n{body}"


def build_pipeline(random_state: int = RANDOM_STATE) -> Pipeline:
    features = FeatureUnion(
        [
            (
                "words",
                TfidfVectorizer(
                    analyzer="word",
                    ngram_range=(1, 2),
                    sublinear_tf=True,
                    strip_accents="unicode",
                    min_df=1,
                ),
            ),
            (
                "chars",
                TfidfVectorizer(
                    analyzer="char_wb",
                    ngram_range=(3, 5),
                    sublinear_tf=True,
                    strip_accents="unicode",
                    min_df=2,
                ),
            ),
        ]
    )
    model = LogisticRegression(
        C=10.0, class_weight="balanced", max_iter=5000, random_state=random_state
    )
    return Pipeline([("features", features), ("model", model)])


class BaselineClassifier:
    def __init__(self, pipeline: Pipeline) -> None:
        self.pipeline = pipeline

    @classmethod
    def train(
        cls, examples: list[TrainingExample], random_state: int = RANDOM_STATE
    ) -> "BaselineClassifier":
        labels = {example.category for example in examples}
        if len(labels) < 2:
            raise TrainingSetError("the training set needs at least two categories")
        pipeline = build_pipeline(random_state)
        pipeline.fit(
            [classifier_text(e.subject, e.body) for e in examples],
            [e.category for e in examples],
        )
        return cls(pipeline)

    @classmethod
    def from_file(cls, path: Path, random_state: int = RANDOM_STATE) -> "BaselineClassifier":
        return cls.train(load_examples(path), random_state)

    def predict(self, subject: str, body: str) -> Prediction:
        probabilities: Any = self.pipeline.predict_proba([classifier_text(subject, body)])[0]
        classes = [str(label) for label in self.pipeline.classes_]
        best = max(range(len(classes)), key=lambda index: float(probabilities[index]))
        return Prediction(
            category=cast(Category, classes[best]), confidence=float(probabilities[best])
        )


def cross_validated_accuracy(
    examples: list[TrainingExample], folds: int = 5, random_state: int = RANDOM_STATE
) -> list[float]:
    """Accuracy of each fold of a stratified k-fold split of the training set: how well
    the model fits emails like the ones it was trained on (not the eval sets)."""
    splitter = StratifiedKFold(n_splits=folds, shuffle=True, random_state=random_state)
    scores: Any = cross_val_score(
        build_pipeline(random_state),
        [classifier_text(e.subject, e.body) for e in examples],
        [e.category for e in examples],
        cv=splitter,
        scoring="accuracy",
    )
    return [float(score) for score in scores]
