"""Unit tests for embeddings. Mock mode only: no key, no network."""

import math
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.llm.embeddings import (
    MOCK_EMBEDDING_DIMENSIONS,
    MOCK_EMBEDDING_MODEL,
    EmbeddingError,
    active_embedding_model,
    embed_texts,
    mock_embedding,
    stem,
    tokenize,
    vectors_from_response,
)

API_DIR = Path(__file__).resolve().parents[1]
MOCK_SETTINGS = Settings(llm_mock=True)


def cosine(first: list[float], second: list[float]) -> float:
    return sum(a * b for a, b in zip(first, second, strict=True))


def test_mock_embedding_is_deterministic() -> None:
    assert mock_embedding("Where is my parcel?") == mock_embedding("Where is my parcel?")


def test_mock_embedding_is_the_same_in_another_process() -> None:
    """Python's hash() is salted per process; the mock must not depend on it."""
    script = (
        "from app.llm.embeddings import mock_embedding;"
        "print(repr(sum(i * v for i, v in enumerate(mock_embedding('refund my order')))))"
    )
    outputs = set()
    for seed in ("1", "2"):
        environment = {**os.environ, "PYTHONHASHSEED": seed}
        result = subprocess.run(  # noqa: S603 (fixed command, no user input)
            [sys.executable, "-c", script],
            cwd=API_DIR,
            env=environment,
            capture_output=True,
            text=True,
            check=True,
        )
        outputs.add(result.stdout.strip())

    expected = sum(i * v for i, v in enumerate(mock_embedding("refund my order")))
    assert outputs == {repr(expected)}


def test_mock_embedding_is_unit_length_with_fixed_dimensions() -> None:
    vector = mock_embedding("I want my money back")

    assert len(vector) == MOCK_EMBEDDING_DIMENSIONS
    assert math.isclose(math.sqrt(sum(value * value for value in vector)), 1.0)


def test_text_without_usable_words_gives_a_zero_vector() -> None:
    assert not any(mock_embedding("?! ... the and"))


def test_stemming_groups_word_forms() -> None:
    assert {stem("refund"), stem("refunds"), stem("refunded")} == {"refund"}
    assert {stem("ship"), stem("shipped"), stem("shipping")} == {"ship"}
    assert {stem("deliveries"), stem("delivery")} == {"delivery"}
    assert {stem("damage"), stem("damaged")} == {"damag"}
    assert stem("address") == "address"


def test_tokenize_drops_stopwords_and_case() -> None:
    assert tokenize("I want MY Refund, please!") == ["refund"]


def test_shared_words_mean_higher_similarity() -> None:
    query = mock_embedding("my package is delayed")
    related = mock_embedding("Delayed or late packages: if your package is late, check tracking.")
    unrelated = mock_embedding("Wash linen at 30 degrees on a gentle cycle.")

    assert cosine(query, related) > cosine(query, unrelated)


@pytest.mark.asyncio
async def test_embed_texts_in_mock_mode_keeps_order() -> None:
    vectors = await embed_texts(["refund", "shipping"], MOCK_SETTINGS)

    assert vectors == [mock_embedding("refund"), mock_embedding("shipping")]
    assert await embed_texts([], MOCK_SETTINGS) == []


def test_active_model_depends_on_mock_mode() -> None:
    assert active_embedding_model(MOCK_SETTINGS) == MOCK_EMBEDDING_MODEL
    real = Settings(llm_mock=False, embedding_model="openrouter/some/model")
    assert active_embedding_model(real) == "openrouter/some/model"


@pytest.mark.asyncio
async def test_real_mode_without_key_fails_clearly() -> None:
    settings = Settings(llm_mock=False, openrouter_api_key=None)

    with pytest.raises(EmbeddingError, match="OPENROUTER_API_KEY"):
        await embed_texts(["hello"], settings)


def test_vectors_from_response_orders_by_index() -> None:
    data = [
        {"index": 1, "embedding": [0.0, 1.0]},
        SimpleNamespace(index=0, embedding=[1.0, 0.0]),
    ]

    assert vectors_from_response(data, expected_count=2) == [[1.0, 0.0], [0.0, 1.0]]


def test_vectors_from_response_rejects_a_wrong_count() -> None:
    with pytest.raises(EmbeddingError, match="expected 2"):
        vectors_from_response([{"index": 0, "embedding": [1.0]}], expected_count=2)


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (None, "no list"),
        ([{"index": 0}], "missing or empty"),
        ([{"index": 0, "embedding": []}], "missing or empty"),
        ([{"index": 0, "embedding": ["a"]}], "non-numeric"),
        ([{"index": 0, "embedding": [float("nan")]}], "NaN"),
        ([{"index": "0", "embedding": [1.0]}], "non-integer index"),
        ([42], "unexpected embedding result type"),
    ],
)
def test_malformed_provider_responses_raise_embedding_error(data: object, message: str) -> None:
    with pytest.raises(EmbeddingError, match=message):
        vectors_from_response(data, expected_count=1)


def test_mixed_dimensions_raise_embedding_error() -> None:
    data = [{"index": 0, "embedding": [1.0, 0.0]}, {"index": 1, "embedding": [1.0]}]

    with pytest.raises(EmbeddingError, match="mixed dimensions"):
        vectors_from_response(data, expected_count=2)


def test_missing_index_keeps_provider_order() -> None:
    data = [{"embedding": [1.0]}, {"embedding": [2.0]}]

    assert vectors_from_response(data, expected_count=2) == [[1.0], [2.0]]
