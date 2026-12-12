"""Real-mode embeddings with LiteLLM's `aembedding` replaced by a fake: no key, no network.

These tests import the real LiteLLM package (a few seconds), so they check that our
code calls the function that actually exists, with the arguments we expect.
"""

import importlib
import os
from collections.abc import Sequence
from types import ModuleType, SimpleNamespace

import pytest
from pydantic import SecretStr

from app.config import Settings
from app.llm.embeddings import EMBEDDING_BATCH_SIZE, EmbeddingError, embed_texts

# The provider is faked here; these tests exercise real-mode code without a spend ledger.
pytestmark = pytest.mark.usefixtures("unmetered_llm")

FAKE_KEY = "sk-test-not-a-real-key"
REAL_SETTINGS = Settings(
    llm_mock=False, openrouter_api_key=SecretStr(FAKE_KEY), embedding_model="openrouter/test/model"
)


@pytest.fixture(scope="module")
def litellm() -> ModuleType:
    # Use the cost map bundled with the package instead of downloading it at import.
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    return importlib.import_module("litellm")


class FakeAEmbedding:
    """Stands in for litellm.aembedding and records every call."""

    def __init__(self, dimensions: int = 3) -> None:
        self.calls: list[dict[str, object]] = []
        self.dimensions = dimensions

    async def __call__(self, **kwargs: object) -> SimpleNamespace:
        self.calls.append(kwargs)
        texts = kwargs["input"]
        assert isinstance(texts, list)
        # Reversed on purpose: the code must order results by `index`.
        data = [
            {"index": index, "embedding": [float(len(text))] * self.dimensions}
            for index, text in reversed(list(enumerate(texts)))
        ]
        return SimpleNamespace(data=data)


@pytest.mark.asyncio
async def test_real_mode_batches_requests_and_keeps_order(
    litellm: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeAEmbedding()
    monkeypatch.setattr(litellm, "aembedding", fake)
    texts: Sequence[str] = ["x" * (index + 1) for index in range(2 * EMBEDDING_BATCH_SIZE + 2)]

    vectors = await embed_texts(texts, REAL_SETTINGS)

    assert [len(call["input"]) for call in fake.calls] == [64, 64, 2]  # type: ignore[arg-type]
    assert all(call["model"] == "openrouter/test/model" for call in fake.calls)
    assert all(call["api_key"] == FAKE_KEY for call in fake.calls)
    assert vectors == [[float(len(text))] * 3 for text in texts]


@pytest.mark.asyncio
async def test_provider_error_is_wrapped_without_details(
    litellm: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def failing(**kwargs: object) -> SimpleNamespace:
        raise RuntimeError(f"provider rejected key {FAKE_KEY}")

    monkeypatch.setattr(litellm, "aembedding", failing)

    with pytest.raises(EmbeddingError, match="embedding request failed: RuntimeError") as caught:
        await embed_texts(["hello"], REAL_SETTINGS)
    assert FAKE_KEY not in str(caught.value)
    assert isinstance(caught.value.__cause__, RuntimeError)


@pytest.mark.asyncio
async def test_malformed_provider_response_is_an_embedding_error(
    litellm: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def no_data(**kwargs: object) -> SimpleNamespace:
        return SimpleNamespace()

    monkeypatch.setattr(litellm, "aembedding", no_data)

    with pytest.raises(EmbeddingError, match="no list"):
        await embed_texts(["hello"], REAL_SETTINGS)


@pytest.mark.asyncio
async def test_dimensions_must_match_across_batches(
    litellm: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    fakes = iter([FakeAEmbedding(dimensions=3), FakeAEmbedding(dimensions=4)])

    async def changing_dimensions(**kwargs: object) -> SimpleNamespace:
        return await next(fakes)(**kwargs)

    monkeypatch.setattr(litellm, "aembedding", changing_dimensions)

    with pytest.raises(EmbeddingError, match="mixed dimensions"):
        await embed_texts(["a"] * (EMBEDDING_BATCH_SIZE + 1), REAL_SETTINGS)
