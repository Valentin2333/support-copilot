"""Text embeddings: LiteLLM in real mode, deterministic lexical hashing in mock mode.

Mock mode (`LLM_MOCK=true`, the default) needs no key and no network. Its vectors are
*lexical*: two texts are similar when they share (stemmed) words, not when they mean
the same thing. "I want my money back" finds the refund policy because the policy says
"money back"; it would not match "reimbursement" the way a real embedding model does.
That is enough to test the retrieval pipeline end to end, not to judge retrieval quality.
"""

import hashlib
import math
import re
from collections import Counter
from collections.abc import Sequence
from itertools import batched, pairwise
from typing import Any

from app.config import Settings, get_settings

MOCK_EMBEDDING_MODEL = "mock/lexical-hash-v1"
MOCK_EMBEDDING_DIMENSIONS = 2048
# Word pairs ("money back") count half as much as single words.
MOCK_BIGRAM_WEIGHT = 0.5

EMBEDDING_BATCH_SIZE = 64
EMBEDDING_TIMEOUT_SECONDS = 30.0

_TOKEN_RE = re.compile(r"[a-z0-9]+")
# Common English words, plus support-email filler ("want", "still", the "hasn" of
# "hasn't"), that carry no meaning for retrieval.
_STOPWORDS_TEXT = """
    a an the and or but if then so of to in on at for from by with about as into
    is are was were be been being am it its this that these those there here
    i me my mine we us our ours you your yours he him his she her they them their
    do does did doing have has had having can could will would shall should may might must
    not no nor what when where which who whom how why all any some just very too also
    please hi hello thanks thank dear regards
    want need get got would like still yet already know
    isn aren wasn weren hasn haven hadn doesn don didn won wouldn can cannot couldn shouldn
"""
_STOPWORDS = frozenset(_STOPWORDS_TEXT.split())


class EmbeddingError(RuntimeError):
    """Embeddings could not be produced (missing key, provider error, bad response)."""


def active_embedding_model(settings: Settings) -> str:
    """The model name stored next to each vector, so search compares like with like."""
    return MOCK_EMBEDDING_MODEL if settings.llm_mock else settings.embedding_model


async def embed_texts(texts: Sequence[str], settings: Settings | None = None) -> list[list[float]]:
    """Return one embedding per text, in the same order."""
    settings = settings or get_settings()
    if not texts:
        return []
    if settings.llm_mock:
        return [mock_embedding(text) for text in texts]
    return await _embed_with_litellm(texts, settings)


# --- Mock mode ----------------------------------------------------------------------


def stem(word: str) -> str:
    """Very light suffix stripping: 'refunded', 'refunds' -> 'refund'; 'shipping' -> 'ship'."""
    if len(word) <= 3:
        return word
    if word.endswith("ies") and len(word) > 4:
        word = word[:-3] + "y"
    elif word.endswith("ing") and len(word) > 5:
        word = _undouble(word[:-3])
    elif word.endswith("ed") and len(word) > 4:
        word = _undouble(word[:-2])
    elif word.endswith("s") and not word.endswith("ss"):
        word = word[:-1]
    # 'damage' and 'damaged' both become 'damag'.
    if word.endswith("e") and len(word) > 4:
        word = word[:-1]
    return word


def _undouble(word: str) -> str:
    """'shipp' -> 'ship', but keep 'll', 'ss' and 'zz' ('fall', 'address')."""
    if len(word) >= 3 and word[-1] == word[-2] and word[-1] not in "aeiouylsz":
        return word[:-1]
    return word


def tokenize(text: str) -> list[str]:
    words = _TOKEN_RE.findall(text.lower())
    return [stem(word) for word in words if len(word) > 1 and word not in _STOPWORDS]


def mock_embedding(text: str, dimensions: int = MOCK_EMBEDDING_DIMENSIONS) -> list[float]:
    """Feature hashing: each stemmed word and word pair adds weight to one dimension.

    Uses blake2b, not Python's hash(), because hash() changes between processes and
    the stored vectors must match the query vectors computed later. Returns a unit
    vector, or all zeros for text with no usable words.
    """
    tokens = tokenize(text)
    bigrams = [f"{first} {second}" for first, second in pairwise(tokens)]
    vector = [0.0] * dimensions
    for feature, count in Counter([*tokens, *bigrams]).items():
        digest = int.from_bytes(hashlib.blake2b(feature.encode(), digest_size=8).digest())
        index = digest % dimensions
        # A second, independent bit chooses the sign, so collisions tend to cancel out
        # instead of always adding up.
        sign = 1.0 if (digest >> 63) & 1 else -1.0
        weight = (1.0 + math.log(count)) * (MOCK_BIGRAM_WEIGHT if " " in feature else 1.0)
        vector[index] += sign * weight
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0.0:
        return vector
    return [value / norm for value in vector]


# --- Real mode ----------------------------------------------------------------------


async def _embed_with_litellm(texts: Sequence[str], settings: Settings) -> list[list[float]]:
    if settings.openrouter_api_key is None:
        raise EmbeddingError(
            "OPENROUTER_API_KEY is not set. Set it, or use LLM_MOCK=true for mock embeddings."
        )
    # Imported here, not at module level: LiteLLM is a large import that mock mode,
    # the tests and CI never need.
    import litellm

    vectors: list[list[float]] = []
    for batch in batched(texts, EMBEDDING_BATCH_SIZE):
        try:
            response = await litellm.aembedding(
                model=settings.embedding_model,
                input=list(batch),
                api_key=settings.openrouter_api_key.get_secret_value(),
                timeout=EMBEDDING_TIMEOUT_SECONDS,
            )
        except Exception as error:
            # Only the exception type: provider messages can echo request details.
            raise EmbeddingError(f"embedding request failed: {type(error).__name__}") from error
        vectors.extend(vectors_from_response(getattr(response, "data", None), len(batch)))
    check_same_dimensions(vectors)
    return vectors


def vectors_from_response(data: Any, expected_count: int) -> list[list[float]]:
    """Read and validate the vectors of an OpenAI-style embedding response.

    Items are ordered by their `index` field (provider order if it is missing). Any
    malformed response raises EmbeddingError instead of a KeyError or TypeError deep
    inside ingestion or search.
    """
    if not isinstance(data, list):
        raise EmbeddingError("embedding response has no list of results")
    if len(data) != expected_count:
        raise EmbeddingError(f"expected {expected_count} embeddings, got {len(data)}")
    items = [_as_dict(item) for item in data]
    ordered = sorted(enumerate(items), key=lambda pair: _index_of(pair[1], default=pair[0]))
    vectors = [_vector_of(item) for _, item in ordered]
    check_same_dimensions(vectors)
    return vectors


def check_same_dimensions(vectors: Sequence[Sequence[float]]) -> None:
    dimensions = {len(vector) for vector in vectors}
    if len(dimensions) > 1:
        raise EmbeddingError(f"embeddings have mixed dimensions: {sorted(dimensions)}")


def _vector_of(item: dict[str, Any]) -> list[float]:
    raw = item.get("embedding")
    if not isinstance(raw, list) or not raw:
        raise EmbeddingError("embedding result is missing or empty")
    try:
        vector = [float(value) for value in raw]
    except (TypeError, ValueError) as error:
        raise EmbeddingError("embedding contains a non-numeric value") from error
    if not all(math.isfinite(value) for value in vector):
        raise EmbeddingError("embedding contains NaN or infinity")
    return vector


def _index_of(item: dict[str, Any], default: int) -> int:
    index = item.get("index", default)
    if not isinstance(index, int):
        raise EmbeddingError("embedding result has a non-integer index")
    return index


def _as_dict(item: Any) -> dict[str, Any]:
    """LiteLLM returns plain dicts or Pydantic objects depending on the provider."""
    if isinstance(item, dict):
        return item
    model_dump = getattr(item, "model_dump", None)
    if callable(model_dump):
        return dict(model_dump())
    if hasattr(item, "__dict__"):
        return dict(vars(item))
    raise EmbeddingError(f"unexpected embedding result type: {type(item).__name__}")
