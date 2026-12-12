"""Leakage check: no training email may equal, nearly equal or contain an eval email.

Training on the eval set would make the baseline's scores meaningless. The check
normalises every text first (Unicode NFKC, case folded, accents and punctuation removed,
whitespace collapsed) and flags a training/eval pair when any of these holds:

- exact duplicate: the same subject + body, or the same body;
- near duplicate: Jaccard similarity of the character 5-gram sets of the bodies is at
  least `NEAR_DUPLICATE_THRESHOLD`. One changed word in a long email stays far above
  it; two emails that only share a greeting and a sign-off stay far below;
- contained: at least `CONTAINMENT_THRESHOLD` of the smaller body's character 5-grams
  appear in the other (|A ∩ B| / min(|A|, |B|)). This catches an eval email copied
  into a training email and padded with other text, which lowers Jaccard but not this;
- shared sentence: the bodies share a run of `PHRASE_WORDS` words, unless every shared
  run lies inside a phrase of `BOILERPLATE` (stock wording that any customer could
  write, listed with the reason it is allowed). Copying one distinctive sentence of an
  eval email is caught here even when the rest differs.
"""

import re
import unicodedata
from dataclasses import dataclass

NEAR_DUPLICATE_THRESHOLD = 0.6
CONTAINMENT_THRESHOLD = 0.8
SHINGLE = 5
PHRASE_WORDS = 8

# Normalised phrases that may appear in both sets. Each needs a reason.
BOILERPLATE: dict[str, str] = {
    # The plainest way to say you cannot sign in. It is shared by the eval case
    # `other-password-reset` and the training template "I can't log in to my account,
    # the reset email never arrives." The rest of the two emails differs (Jaccard 0.29
    # and containment 0.58 on character 5-grams for the closest pair).
    "i can t log in to my account": "standard statement of a login problem",
}

_NON_WORD = re.compile(r"[^0-9a-z]+")


@dataclass(frozen=True)
class Text:
    id: str
    subject: str
    body: str


@dataclass(frozen=True)
class Overlap:
    train_id: str
    eval_id: str
    kind: str  # exact_email | exact_body | near_duplicate | contained | shared_sentence
    similarity: float  # 1.0 for exact; Jaccard; containment; or the shared word run's share
    phrase: str = ""  # shared_sentence: the first shared run of words


@dataclass(frozen=True)
class ClosestPair:
    score: float
    train_id: str
    eval_id: str


@dataclass(frozen=True)
class LeakageSummary:
    """The closest pairs on each measure and the shared runs excused as boilerplate."""

    jaccard: ClosestPair
    containment: ClosestPair
    boilerplate_pairs: list[tuple[str, str, str]]  # (train id, eval id, phrase)


@dataclass(frozen=True)
class _Prepared:
    id: str
    shingles: frozenset[str]
    phrases: frozenset[str]


def normalise(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", text).casefold())
    without_accents = "".join(char for char in decomposed if not unicodedata.combining(char))
    return _NON_WORD.sub(" ", without_accents).strip()


def shingles(text: str, size: int = SHINGLE) -> frozenset[str]:
    normal = normalise(text)
    if len(normal) <= size:
        return frozenset({normal}) if normal else frozenset()
    return frozenset(normal[i : i + size] for i in range(len(normal) - size + 1))


def word_runs(text: str, size: int = PHRASE_WORDS) -> frozenset[str]:
    words = normalise(text).split()
    return frozenset(" ".join(words[i : i + size]) for i in range(len(words) - size + 1))


def jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def containment(a: frozenset[str], b: frozenset[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def is_boilerplate(run: str) -> bool:
    return any(run in phrase for phrase in BOILERPLATE)


def _prepare(text: Text) -> _Prepared:
    return _Prepared(text.id, shingles(text.body), word_runs(text.body))


def _pair_overlap(mine: _Prepared, theirs: _Prepared, threshold: float) -> Overlap | None:
    similarity = jaccard(mine.shingles, theirs.shingles)
    if similarity >= threshold:
        return Overlap(mine.id, theirs.id, "near_duplicate", similarity)
    contained = containment(mine.shingles, theirs.shingles)
    if contained >= CONTAINMENT_THRESHOLD:
        return Overlap(mine.id, theirs.id, "contained", contained)
    shared = sorted(run for run in mine.phrases & theirs.phrases if not is_boilerplate(run))
    if shared:
        share = len(shared) / min(len(mine.phrases), len(theirs.phrases))
        return Overlap(mine.id, theirs.id, "shared_sentence", share, shared[0])
    return None


def find_overlaps(
    train: list[Text], evals: list[Text], threshold: float = NEAR_DUPLICATE_THRESHOLD
) -> list[Overlap]:
    eval_emails = {normalise(f"{t.subject}\n{t.body}"): t.id for t in evals}
    eval_bodies = {normalise(t.body): t.id for t in evals}
    prepared = [_prepare(t) for t in evals]
    overlaps: list[Overlap] = []
    for example in train:
        email_key = normalise(f"{example.subject}\n{example.body}")
        body_key = normalise(example.body)
        if email_key in eval_emails:
            overlaps.append(Overlap(example.id, eval_emails[email_key], "exact_email", 1.0))
            continue
        if body_key in eval_bodies:
            overlaps.append(Overlap(example.id, eval_bodies[body_key], "exact_body", 1.0))
            continue
        mine = _prepare(example)
        for theirs in prepared:
            overlap = _pair_overlap(mine, theirs, threshold)
            if overlap is not None:
                overlaps.append(overlap)
    return overlaps


def summarise_leakage(train: list[Text], evals: list[Text]) -> LeakageSummary:
    """The closest training/eval pairs on each measure, for the report."""
    prepared = [_prepare(t) for t in evals]
    best_jaccard = ClosestPair(0.0, "", "")
    best_containment = ClosestPair(0.0, "", "")
    excused: list[tuple[str, str, str]] = []
    for example in train:
        mine = _prepare(example)
        for theirs in prepared:
            similarity = jaccard(mine.shingles, theirs.shingles)
            if similarity > best_jaccard.score:
                best_jaccard = ClosestPair(similarity, mine.id, theirs.id)
            contained = containment(mine.shingles, theirs.shingles)
            if contained > best_containment.score:
                best_containment = ClosestPair(contained, mine.id, theirs.id)
            excused += [
                (mine.id, theirs.id, run)
                for run in sorted(mine.phrases & theirs.phrases)
                if is_boilerplate(run)
            ]
    return LeakageSummary(best_jaccard, best_containment, excused)
