"""The training set never contains an eval or held-out email: exactly, nearly or in part."""

from app.ml.baseline import load_examples
from evals.dataset import HELDOUT_PATH, load_cases
from evals.leakage import (
    BOILERPLATE,
    CONTAINMENT_THRESHOLD,
    NEAR_DUPLICATE_THRESHOLD,
    Text,
    containment,
    find_overlaps,
    jaccard,
    normalise,
    shingles,
    summarise_leakage,
    word_runs,
)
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


PADDING = (
    "Before I get to my question, some background on our household. We moved house in "
    "the spring and have been furnishing every room slowly, one piece at a time, mostly "
    "from small independent shops. The kitchen took longest because we wanted plates, "
    "bowls and linen that match the old oak table my grandmother left us. My partner "
    "prefers pale colours, I like darker glazes, and the children just want everything "
    "to survive the dishwasher. We also host a lot of dinners for friends and neighbours."
)


def test_the_check_finds_an_eval_email_padded_inside_a_longer_one() -> None:
    original = next(t for t in EVALS if 150 <= len(t.body) <= 300)
    padded = Text("t-padded", "Hello", f"{PADDING}\n\n{original.body}\n\n{PADDING.upper()}")
    mine, theirs = shingles(padded.body), shingles(original.body)
    # Jaccard alone would miss it: the padding dilutes the union.
    assert jaccard(mine, theirs) < NEAR_DUPLICATE_THRESHOLD
    assert containment(mine, theirs) >= CONTAINMENT_THRESHOLD

    [overlap] = find_overlaps([padded], [original])

    assert (overlap.train_id, overlap.eval_id, overlap.kind) == (
        "t-padded",
        original.id,
        "contained",
    )


def test_the_check_finds_one_copied_sentence_in_an_otherwise_different_email() -> None:
    original = Text(
        "e-1",
        "Mug",
        "Hi, the blue speckled mug I ordered arrived with a hairline crack along the handle. "
        "What can you do? Thanks, Priya",
    )
    copied = Text(
        "t-copied",
        "Order",
        f"{PADDING} Anyway, the blue speckled mug I ordered arrived with a hairline crack.",
    )

    [overlap] = find_overlaps([copied], [original])

    assert overlap.kind == "shared_sentence"
    assert overlap.phrase in "the blue speckled mug i ordered arrived with a hairline crack"


def test_listed_boilerplate_is_not_a_shared_sentence() -> None:
    phrase = "i can t log in to my account"
    assert phrase in BOILERPLATE
    first = Text("e-1", "Login", f"Hello, {phrase}. I tried everything on my phone. Mia")
    second = Text("t-1", "Help", f"{PADDING} {phrase} since Tuesday, please advise.")

    assert word_runs(first.body) & word_runs(second.body)
    assert find_overlaps([second], [first]) == []
    assert summarise_leakage([second], [first]).boilerplate_pairs == [("t-1", "e-1", phrase)]


def test_containment_is_measured_against_the_smaller_set() -> None:
    small, large = frozenset({"a", "b"}), frozenset({"a", "b", "c", "d"})
    assert containment(small, large) == 1.0
    assert containment(large, small) == 1.0
    assert containment(frozenset(), large) == 0.0


def test_the_real_data_stays_well_below_every_threshold() -> None:
    summary = summarise_leakage(TRAIN, EVALS)

    assert summary.jaccard.score < NEAR_DUPLICATE_THRESHOLD
    assert summary.containment.score < CONTAINMENT_THRESHOLD
    # Every excused shared run is a listed boilerplate phrase.
    assert all(any(run in p for p in BOILERPLATE) for _, _, run in summary.boilerplate_pairs)
