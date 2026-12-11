"""Leakage check: no training email may equal or nearly equal an eval or held-out email.

Training on the eval set would make the baseline's scores meaningless. Two checks:

- exact duplicates after normalisation (Unicode NFKC, case folded, accents and
  punctuation removed, whitespace collapsed), on subject + body and on the body alone;
- near duplicates: Jaccard similarity of character 5-gram sets of the normalised
  bodies at or above `NEAR_DUPLICATE_THRESHOLD`. Two emails that share a whole
  sentence frame and most of their wording land well above it; emails that only share
  a greeting and a sign-off stay far below.
"""

import re
import unicodedata
from dataclasses import dataclass

NEAR_DUPLICATE_THRESHOLD = 0.6
SHINGLE = 5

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
    kind: str  # exact_email | exact_body | near_duplicate
    similarity: float


def normalise(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", text).casefold())
    without_accents = "".join(char for char in decomposed if not unicodedata.combining(char))
    return _NON_WORD.sub(" ", without_accents).strip()


def shingles(text: str, size: int = SHINGLE) -> frozenset[str]:
    normal = normalise(text)
    if len(normal) <= size:
        return frozenset({normal}) if normal else frozenset()
    return frozenset(normal[i : i + size] for i in range(len(normal) - size + 1))


def jaccard(a: frozenset[str], b: frozenset[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def find_overlaps(
    train: list[Text], evals: list[Text], threshold: float = NEAR_DUPLICATE_THRESHOLD
) -> list[Overlap]:
    eval_emails = {normalise(f"{t.subject}\n{t.body}"): t.id for t in evals}
    eval_bodies = {normalise(t.body): t.id for t in evals}
    eval_shingles = [(t.id, shingles(t.body)) for t in evals]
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
        mine = shingles(example.body)
        for eval_id, theirs in eval_shingles:
            similarity = jaccard(mine, theirs)
            if similarity >= threshold:
                overlaps.append(Overlap(example.id, eval_id, "near_duplicate", similarity))
    return overlaps


def max_similarity(train: list[Text], evals: list[Text]) -> tuple[float, str, str]:
    """The closest training/eval pair: (similarity, train id, eval id). For the report."""
    eval_shingles = [(t.id, shingles(t.body)) for t in evals]
    best = (0.0, "", "")
    for example in train:
        mine = shingles(example.body)
        for eval_id, theirs in eval_shingles:
            similarity = jaccard(mine, theirs)
            if similarity > best[0]:
                best = (similarity, example.id, eval_id)
    return best
