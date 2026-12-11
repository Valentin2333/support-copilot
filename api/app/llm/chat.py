"""Structured chat completions: the one place where the app talks to a chat model.

Every chat call goes through `ChatClient.complete`, which returns a validated Pydantic
model or raises `LLMError`:

- Real mode (`LLM_MOCK=false`) calls LiteLLM's `acompletion` with `LLM_MODEL` and asks
  for JSON that matches the output model's schema. The answer is parsed and validated
  with Pydantic; anything that does not validate is an error, never a partial result.
- Mock mode (`LLM_MOCK=true`, the default) calls the deterministic `mock` function the
  caller passes in, and validates its result the same way. No key, no network.

Only the final structured answer is returned. Any reasoning text a provider sends
along is ignored and never stored.

Logging, retries and a fallback model (milestone 5) belong in `ChatClient.complete`,
so every caller gets them without changes.
"""

import json
import re
from collections.abc import Callable, Sequence
from typing import Any, Literal, Protocol, TypedDict

from pydantic import BaseModel, ValidationError

from app.config import Settings, get_settings

LLM_TIMEOUT_SECONDS = 45.0

_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


class LLMError(RuntimeError):
    """A chat call failed: missing key, provider error, timeout or an invalid answer.

    The message is safe to store and show: it never contains provider messages, which
    can echo request details.
    """


class ChatMessage(TypedDict):
    role: Literal["system", "user"]
    content: str


class StructuredChat(Protocol):
    """What the agent needs from a chat model. Tests pass their own implementation."""

    async def complete[OutputT: BaseModel](
        self,
        *,
        task: str,
        messages: Sequence[ChatMessage],
        output_model: type[OutputT],
        mock: Callable[[], OutputT],
    ) -> OutputT: ...


class ChatClient:
    """The production `StructuredChat`: LiteLLM in real mode, `mock()` in mock mode."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    @property
    def model_name(self) -> str:
        return "mock/deterministic-v1" if self.settings.llm_mock else self.settings.llm_model

    async def complete[OutputT: BaseModel](
        self,
        *,
        task: str,
        messages: Sequence[ChatMessage],
        output_model: type[OutputT],
        mock: Callable[[], OutputT],
    ) -> OutputT:
        """Run one chat call named `task` (e.g. 'classify') and return its validated answer."""
        if self.settings.llm_mock:
            # Same validation as a real answer, so mock answers cannot drift from the schema.
            return output_model.model_validate(mock().model_dump())
        content = await self._complete_with_litellm(task, messages, output_model)
        return parse_structured_answer(task, content, output_model)

    async def _complete_with_litellm(
        self, task: str, messages: Sequence[ChatMessage], output_model: type[BaseModel]
    ) -> str:
        if self.settings.openrouter_api_key is None:
            raise LLMError("OPENROUTER_API_KEY is not set. Set it, or use LLM_MOCK=true.")
        # Imported here, not at module level: mock mode, the tests and CI never need it.
        import litellm

        try:
            response = await litellm.acompletion(
                model=self.settings.llm_model,
                messages=[dict(message) for message in messages],
                response_format=response_format_for(output_model),
                api_key=self.settings.openrouter_api_key.get_secret_value(),
                timeout=LLM_TIMEOUT_SECONDS,
                temperature=0,
            )
        except Exception as error:
            # Only the exception type: provider messages can echo request details.
            raise LLMError(f"{task}: chat request failed ({type(error).__name__})") from error
        return first_message_content(task, response)


def response_format_for(output_model: type[BaseModel]) -> dict[str, Any]:
    """An OpenAI-style JSON-schema response format for `output_model`.

    `strict` is off because not every provider behind OpenRouter accepts every JSON
    Schema keyword in strict mode (length limits, number ranges). Pydantic validates
    the answer either way.
    """
    return {
        "type": "json_schema",
        "json_schema": {
            "name": output_model.__name__,
            "schema": output_model.model_json_schema(),
            "strict": False,
        },
    }


def first_message_content(task: str, response: Any) -> str:
    try:
        content = response.choices[0].message.content
    except (AttributeError, IndexError, TypeError) as error:
        raise LLMError(f"{task}: the response had no message") from error
    if not isinstance(content, str) or not content.strip():
        raise LLMError(f"{task}: the response was empty")
    return content


def parse_structured_answer[OutputT: BaseModel](
    task: str, content: str, output_model: type[OutputT]
) -> OutputT:
    """Parse the model's JSON answer. Tolerates a ```json fence, nothing else."""
    text = content.strip()
    fenced = _CODE_FENCE_RE.match(text)
    if fenced:
        text = fenced.group(1)
    try:
        return output_model.model_validate(json.loads(text))
    except (json.JSONDecodeError, ValidationError) as error:
        raise LLMError(
            f"{task}: the answer did not match the {output_model.__name__} schema"
        ) from error
