"""The training set never contains an eval or held-out email, exactly or nearly."""

from app.ml.baseline import load_examples
from evals.dataset import HELDOUT_PATH, load_cases
from evals.leakage import Text, find_overlaps, jaccard, normalise, shingles
from evals.train_set import TRAIN_PATH

TRAIN = [Text(e.id, e.subject, e.body) for e in load_examples(TRAIN_PATH)]
EVALS = [
    Text(case.id, case.email.subject, case.email.body)
    for case in [*load_cases(), *load_cases(HELDOUT_PATH)]
]


def test_no_training_email_equals_an_eval_email_after_normalisation() -> None:
    eval_emails = {normalise(f"{t.subject}\n{t.body}") for t in EVALS}
    eval_bodies = {normalise(t.body) for t in EVALS}

    assert not [t.id for t in TRAIN if normalise(f"{t.subject}\n{t.body}") in eval_emails]
    assert not [t.id for t in TRAIN if normalise(t.body) in eval_bodies]
    # And exactly, before any normalisation.
    assert not {t.body for t in TRAIN} & {t.body for t in EVALS}


def test_no_training_email_nearly_equals_an_eval_email() -> None:
    assert find_overlaps(TRAIN, EVALS) == []


def test_normalisation_ignores_case_accents_punctuation_and_spacing() -> None:
    assert normalise("Where is  my ORDER #1042?!\n\nThanks, Zoë") == (
        "where is my order 1042 thanks zoe"
    )


def test_the_check_finds_planted_exact_and_near_duplicates() -> None:
    original = EVALS[0]
    exact = Text("t-exact", original.subject.upper(), original.body.replace(",", " ,"))
    body_only = Text("t-body", "Different subject", original.body)
    # One changed word in a long email is still the same email.
    words = original.body.split()
    words[len(words) // 2] = "banana"
    near = Text("t-near", "x", " ".join(words))
    unrelated = Text("t-other", "Hello", "Do you sell gift cards for the holidays?")

    overlaps = find_overlaps([exact, body_only, near, unrelated], [original])

    assert [(o.train_id, o.kind) for o in overlaps] == [
        ("t-exact", "exact_email"),
        ("t-body", "exact_body"),
        ("t-near", "near_duplicate"),
    ]


def test_jaccard_of_shingles() -> None:
    assert jaccard(shingles("abcdef"), shingles("abcdef")) == 1.0
    assert jaccard(shingles("abcdef"), shingles("uvwxyz")) == 0.0
    assert jaccard(frozenset(), shingles("abc")) == 0.0
