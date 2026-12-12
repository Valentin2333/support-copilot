"""The committed training set is valid, balanced and exactly what the seeded script makes."""

import json
from collections import Counter

from app.agent.schemas import CATEGORIES, Category
from app.ml.baseline import load_examples
from evals.leakage import normalise
from evals.train_set import COUNTS, SEED, TRAIN_PATH, generate

EXAMPLES = load_examples(TRAIN_PATH)


def test_the_training_set_has_about_300_emails_in_every_category() -> None:
    assert len(EXAMPLES) == sum(COUNTS.values()) == 300
    by_category = Counter(e.category for e in EXAMPLES)
    assert set(by_category) == set(CATEGORIES)
    assert min(by_category.values()) >= 40


def test_ids_and_emails_are_unique() -> None:
    assert len({e.id for e in EXAMPLES}) == len(EXAMPLES)
    assert len({normalise(f"{e.subject}\n{e.body}") for e in EXAMPLES}) == len(EXAMPLES)


def test_the_committed_file_is_what_the_script_generates_with_its_seed() -> None:
    committed = [json.loads(line) for line in TRAIN_PATH.read_text(encoding="utf-8").splitlines()]
    assert generate(SEED) == committed


def test_the_generator_is_deterministic_per_seed() -> None:
    small: dict[Category, int] = {"refund": 5, "other": 5}
    assert generate(1, small) == generate(1, small)
    assert generate(1, small) != generate(2, small)
