"""The structured chat module. Real mode runs against a fake `litellm.acompletion`:
no key, no network, but the real LiteLLM package, so the function we call must exist."""

import importlib
import json
import os
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from pydantic import SecretStr

from app.agent.schemas import TicketClassification
from app.config import Settings
from app.llm.chat import ChatClient, ChatMessage, LLMError, parse_structured_answer

# The provider is faked here; these tests exercise real-mode code without a spend ledger.
pytestmark = pytest.mark.usefixtures("unmetered_llm")

FAKE_KEY = "sk-test-not-a-real-key"
REAL_SETTINGS = Settings(
    llm_mock=False, openrouter_api_key=SecretStr(FAKE_KEY), llm_model="openrouter/test/chat"
)
MESSAGES: list[ChatMessage] = [
    {"role": "system", "content": "Classify."},
    {"role": "user", "content": "<ticket>Where is #1042?</ticket>"},
]
VALID_ANSWER = {
    "category": "order_status",
    "confidence": 0.9,
    "order_number": "1042",
    "intent": "Asks where the order is.",
}


def mock_answer() -> TicketClassification:
    return TicketClassification.model_validate(VALID_ANSWER)


@pytest.fixture(scope="module")
def litellm() -> ModuleType:
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    return importlib.import_module("litellm")


class FakeCompletion:
    def __init__(self, content: Any) -> None:
        self.content = content
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, **kwargs: Any) -> SimpleNamespace:
        self.calls.append(kwargs)
        message = SimpleNamespace(content=self.content, reasoning_content="private thoughts")
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


async def classify(settings: Settings) -> TicketClassification:
    return await ChatClient(settings).complete(
        task="classify", messages=MESSAGES, output_model=TicketClassification, mock=mock_answer
    )


@pytest.mark.asyncio
async def test_mock_mode_returns_the_mock_answer_without_litellm() -> None:
    assert await classify(Settings(llm_mock=True)) == mock_answer()


@pytest.mark.asyncio
async def test_mock_answers_are_validated_like_real_ones() -> None:
    def broken() -> TicketClassification:
        # model_construct skips validation, like a buggy mock would.
        return TicketClassification.model_construct(
            category="order_status", confidence=3.0, order_number=None, intent="x"
        )

    with pytest.raises(ValueError, match="confidence"):
        await ChatClient(Settings(llm_mock=True)).complete(
            task="classify", messages=MESSAGES, output_model=TicketClassification, mock=broken
        )


@pytest.mark.asyncio
async def test_real_mode_sends_a_json_schema_and_parses_the_answer(
    litellm: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeCompletion(json.dumps(VALID_ANSWER))
    monkeypatch.setattr(litellm, "acompletion", fake)

    result = await classify(REAL_SETTINGS)

    assert result == mock_answer()
    [call] = fake.calls
    assert call["model"] == "openrouter/test/chat"
    assert call["api_key"] == FAKE_KEY
    assert call["temperature"] == 0
    assert call["messages"] == MESSAGES
    schema = call["response_format"]["json_schema"]
    assert call["response_format"]["type"] == "json_schema"
    assert schema["name"] == "TicketClassification"
    assert set(schema["schema"]["required"]) == set(VALID_ANSWER)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("not json at all", "did not match the TicketClassification schema"),
        (json.dumps({**VALID_ANSWER, "category": "teapot"}), "did not match"),
        (json.dumps({**VALID_ANSWER, "extra": 1}), "did not match"),
        ("", "the response was empty"),
        (None, "the response was empty"),
    ],
)
async def test_invalid_answers_raise_llm_error(
    litellm: ModuleType, monkeypatch: pytest.MonkeyPatch, content: Any, message: str
) -> None:
    monkeypatch.setattr(litellm, "acompletion", FakeCompletion(content))

    with pytest.raises(LLMError, match=message):
        await classify(REAL_SETTINGS)


@pytest.mark.asyncio
async def test_provider_errors_are_wrapped_without_details(
    litellm: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def failing(**kwargs: Any) -> None:
        raise RuntimeError(f"401: bad key {FAKE_KEY}")

    monkeypatch.setattr(litellm, "acompletion", failing)

    with pytest.raises(LLMError, match=r"classify: chat request failed \(RuntimeError\)") as caught:
        await classify(REAL_SETTINGS)
    assert FAKE_KEY not in str(caught.value)


@pytest.mark.asyncio
async def test_real_mode_without_a_key_fails_before_calling_out() -> None:
    with pytest.raises(LLMError, match="OPENROUTER_API_KEY"):
        await classify(Settings(llm_mock=False, openrouter_api_key=None))


def test_a_json_code_fence_is_tolerated() -> None:
    fenced = f"```json\n{json.dumps(VALID_ANSWER)}\n```"

    assert parse_structured_answer("classify", fenced, TicketClassification) == mock_answer()
