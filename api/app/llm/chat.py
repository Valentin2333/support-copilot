"""Structured chat completions: the one place where the app talks to a chat model.

Every chat call goes through `ChatClient.complete`, which returns a validated Pydantic
model or raises `LLMError`:

- Real mode (`LLM_MOCK=false`) calls LiteLLM's `acompletion` with `LLM_MODEL` and asks
  for JSON that matches the output model's schema. The answer is parsed and validated
  with Pydantic; anything that does not validate is an error, never a partial result.
- Mock mode (`LLM_MOCK=true`, the default) calls the deterministic `mock` function the
  caller passes in, and validates its result the same way. No key, no network.

Resilience, in real mode:

1. Each attempt has a timeout (`LLM_TIMEOUT_S`). LiteLLM's own retries are off, so the
   attempts below are the only ones, and each is visible in the log.
2. Transient errors (timeouts, rate limits, 5xx, connection errors) are retried up to
   `LLM_MAX_RETRIES` times, waiting with exponential backoff and jitter in between.
   Other errors (bad key, bad request) fail at once: retrying cannot fix them.
3. When the retries are used up, `LLM_FALLBACK_MODEL` (if set) gets one attempt.
4. An answer that does not match the schema is asked for once more.

Every attempt is one row in `llm_calls` (`app/llm/call_log.py`), with the ticket, the
purpose, the attempt number and whether it was the fallback. Only the final structured
answer is returned; any reasoning text a provider sends along is ignored, never stored.
"""

import asyncio
import json
import logging
import random
import re
import time
from collections.abc import Awaitable, Callable, Iterator, Sequence
from dataclasses import dataclass
from itertools import count
from typing import Any, Literal, Protocol, TypedDict
from uuid import UUID, uuid4

from pydantic import BaseModel, ValidationError

from app.config import Settings, get_settings
from app.llm.call_log import (
    LLMCallRecord,
    current_ticket_id,
    elapsed_ms,
    estimate_tokens,
    litellm_metadata,
    logging_enabled,
    purpose_for_task,
    record_call,
    record_invalid_output,
)
from app.llm.retry import backoff_delay, is_retryable

logger = logging.getLogger(__name__)

MOCK_CHAT_MODEL = "mock/deterministic-v1"
# One more try when the answer does not match the schema; never more.
ANSWER_TRIES = 2

_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)

Sleep = Callable[[float], Awaitable[None]]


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


@dataclass(frozen=True)
class ModelPlan:
    """One model to try, and how many attempts it gets."""

    model: str
    attempts: int
    is_fallback: bool


@dataclass(frozen=True)
class ProviderReply:
    response: Any
    call_id: UUID  # the llm_calls row of the attempt that produced it


class ChatClient:
    """The production `StructuredChat`: LiteLLM in real mode, `mock()` in mock mode.

    `sleep` and `rng` exist for tests: a fake clock and a seeded random generator.
    """

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        sleep: Sleep = asyncio.sleep,
        rng: random.Random | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._sleep = sleep
        self._rng = rng or random.Random()  # noqa: S311 - jitter, not cryptography

    @property
    def model_name(self) -> str:
        return MOCK_CHAT_MODEL if self.settings.llm_mock else self.settings.llm_model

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
            return await self._complete_mock(task, messages, output_model, mock)
        self._api_key()  # fail before any attempt when the key is missing
        attempt_numbers = count(1)
        for answer_try in range(1, ANSWER_TRIES + 1):
            reply = await self._send_with_retries(task, messages, output_model, attempt_numbers)
            try:
                content = first_message_content(task, reply.response)
                return parse_structured_answer(task, content, output_model)
            except LLMError:
                await self._mark_invalid_output(reply.call_id)
                if answer_try == ANSWER_TRIES:
                    raise
                logger.warning("%s: the answer did not match the schema; asking again", task)
        raise AssertionError("unreachable")

    # --- Real mode ------------------------------------------------------------------

    async def _send_with_retries(
        self,
        task: str,
        messages: Sequence[ChatMessage],
        output_model: type[BaseModel],
        attempt_numbers: Iterator[int],
    ) -> ProviderReply:
        last_error: Exception | None = None
        for plan in self.model_plans():
            for try_number in range(1, plan.attempts + 1):
                if try_number > 1:
                    await self._sleep(self._backoff(try_number - 1))
                try:
                    return await self._send_once(
                        task, messages, output_model, plan, next(attempt_numbers)
                    )
                except Exception as error:
                    if not is_retryable(error):
                        raise llm_error(task, error) from error
                    last_error = error
                    logger.warning(
                        "%s: attempt with %s failed (%s)", task, plan.model, type(error).__name__
                    )
        if last_error is None:
            raise LLMError(f"{task}: no attempt was made")
        raise llm_error(task, last_error) from last_error

    def model_plans(self) -> list[ModelPlan]:
        """The main model with its retries, then the fallback model once (if set)."""
        main = self.settings.llm_model
        plans = [ModelPlan(main, 1 + self.settings.llm_max_retries, is_fallback=False)]
        fallback = self.settings.llm_fallback_model
        if fallback and fallback != main:
            plans.append(ModelPlan(fallback, 1, is_fallback=True))
        return plans

    async def _send_once(
        self,
        task: str,
        messages: Sequence[ChatMessage],
        output_model: type[BaseModel],
        plan: ModelPlan,
        attempt: int,
    ) -> ProviderReply:
        # Imported here, not at module level: mock mode, the tests and CI never need it.
        import litellm

        call_id = uuid4()
        response = await litellm.acompletion(
            model=plan.model,
            messages=[dict(message) for message in messages],
            response_format=response_format_for(output_model),
            api_key=self._api_key(),
            timeout=self.settings.llm_timeout_s,
            temperature=0,
            num_retries=0,  # LiteLLM must not retry on its own: this module does
            metadata=litellm_metadata(
                call_id=call_id,
                purpose=purpose_for_task(task),
                model_requested=plan.model,
                attempt=attempt,
                fallback_used=plan.is_fallback,
            ),
        )
        return ProviderReply(response=response, call_id=call_id)

    async def _mark_invalid_output(self, call_id: UUID) -> None:
        """Mark the attempt's row: the call worked and was paid for, the answer is unusable.

        LiteLLM writes success rows from a background task, so wait for it first.
        """
        if not logging_enabled():
            return
        from app.llm.litellm_logging import flush_litellm_logging

        await flush_litellm_logging()
        await record_invalid_output(call_id)

    def _api_key(self) -> str:
        key = self.settings.openrouter_api_key
        if key is None:
            raise LLMError("OPENROUTER_API_KEY is not set. Set it, or use LLM_MOCK=true.")
        return key.get_secret_value()

    def _backoff(self, retry: int) -> float:
        settings = self.settings
        return backoff_delay(
            retry, settings.llm_backoff_base_s, settings.llm_backoff_max_s, self._rng
        )

    # --- Mock mode ------------------------------------------------------------------

    async def _complete_mock[OutputT: BaseModel](
        self,
        task: str,
        messages: Sequence[ChatMessage],
        output_model: type[OutputT],
        mock: Callable[[], OutputT],
    ) -> OutputT:
        started = time.perf_counter()
        try:
            # Same validation as a real answer, so mock answers cannot drift from the schema.
            answer = output_model.model_validate(mock().model_dump())
        except Exception as error:
            await record_call(mock_record(task, messages, "", started, error))
            raise
        await record_call(mock_record(task, messages, answer.model_dump_json(), started))
        return answer


def mock_record(
    task: str,
    messages: Sequence[ChatMessage],
    answer_json: str,
    started: float,
    error: Exception | None = None,
) -> LLMCallRecord:
    """A log row for a mock call: no cost, token counts estimated from the text lengths."""
    prompt_tokens = estimate_tokens([message["content"] for message in messages])
    completion_tokens = estimate_tokens([answer_json])
    return LLMCallRecord(
        purpose=purpose_for_task(task),
        model_requested=MOCK_CHAT_MODEL,
        model_used=MOCK_CHAT_MODEL,
        provider="mock",
        status="ok" if error is None else "error",
        error_type=None if error is None else type(error).__name__,
        latency_ms=elapsed_ms(started, time.perf_counter()),
        ticket_id=current_ticket_id(),
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=prompt_tokens + completion_tokens,
        tokens_estimated=True,
        cost_usd=0.0,
        cost_source="mock",
        is_mock=True,
    )


def llm_error(task: str, error: Exception) -> LLMError:
    # Only the exception type: provider messages can echo request details.
    return LLMError(f"{task}: chat request failed ({type(error).__name__})")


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
