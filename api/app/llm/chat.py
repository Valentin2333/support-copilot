"""Structured chat completions: the one place where the app talks to a chat model.

Every chat call goes through `ChatClient.complete`, which returns a validated Pydantic
model or raises `LLMError`:

- Real mode (`LLM_MOCK=false`) calls LiteLLM's `acompletion` with `LLM_MODEL` and asks
  for JSON that matches the output model's schema. The answer is parsed and validated
  with Pydantic; anything that does not validate is an error, never a partial result.
- Mock mode (`LLM_MOCK=true`, the default) calls the deterministic `mock` function the
  caller passes in, and validates its result the same way. No key, no network.

Resilience, in real mode:

1. The whole call has a deadline (`LLM_CALL_DEADLINE_S`), enforced with
   `asyncio.timeout`: retries, backoff, the fallback and the second try of an invalid
   answer all fit inside it. No attempt starts with less than `MIN_ATTEMPT_S` left.
2. Each attempt is capped too: LiteLLM gets `LLM_TIMEOUT_S` (an HTTP read timeout), and
   a hard wall clock a little longer than that stops an attempt that hangs anyway.
   LiteLLM's own retries are off, so every attempt is ours and visible in the log.
3. Transient errors (timeouts, rate limits, 5xx, real connection errors) are retried up
   to `LLM_MAX_RETRIES` times, with exponential backoff and jitter in between. Other
   errors (bad key, bad request) fail at once: retrying cannot fix them.
4. When the retries are used up, `LLM_FALLBACK_MODEL` (if set) gets one attempt.
5. An answer that does not match the schema gets exactly one more attempt.
6. Before every attempt, the daily LLM budget is checked (`app/llm/daily_budget.py`). Once
   it is reached no attempt starts: `DailyBudgetReached` is raised (not an LLMError, and
   never retried).

Every attempt is one row in `llm_calls` (`app/llm/call_log.py`): LiteLLM's callback
writes it, except for an attempt cut off by our own clock, which LiteLLM never sees
end, so this module writes that row itself. Only the final structured answer is
returned; any reasoning text a provider sends along is ignored, never stored.
"""

import asyncio
import json
import logging
import random
import re
import time
from collections.abc import Awaitable, Callable, Iterator, Sequence
from dataclasses import dataclass, field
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
    purpose_for_task,
    record_call,
    record_invalid_output,
)
from app.llm.daily_budget import check_daily_budget
from app.llm.retry import backoff_delay, is_retryable

logger = logging.getLogger(__name__)

MOCK_CHAT_MODEL = "mock/deterministic-v1"
# Do not start another attempt (or wait for one) with less time than this left.
MIN_ATTEMPT_S = 2.0
# The hard wall clock of an attempt is LiteLLM's timeout plus this, so LiteLLM's own
# timeout (which it logs) normally fires first and ours only stops real hangs.
ATTEMPT_GRACE_S = 1.0

_CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)

Sleep = Callable[[float], Awaitable[None]]
Clock = Callable[[], float]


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
    plan: ModelPlan


@dataclass
class Budget:
    """The time left for one `complete()` call."""

    ends_at: float  # a reading of `clock`
    clock: Clock
    call_deadline: asyncio.Timeout  # the asyncio.timeout around the whole call
    attempts: Iterator[int] = field(default_factory=lambda: count(1))
    started_any: bool = False

    def remaining(self) -> float:
        return self.ends_at - self.clock()


class ChatClient:
    """The production `StructuredChat`: LiteLLM in real mode, `mock()` in mock mode.

    `sleep`, `clock` and `rng` exist for tests: a fake clock and a seeded random
    generator, so retries and deadlines are tested without waiting.
    """

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        sleep: Sleep = asyncio.sleep,
        clock: Clock = time.monotonic,
        rng: random.Random | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._sleep = sleep
        self._clock = clock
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
        deadline_s = self.settings.llm_call_deadline_s
        try:
            async with asyncio.timeout(deadline_s) as call_deadline:
                budget = Budget(self._clock() + deadline_s, self._clock, call_deadline)
                return await self._complete_real(task, messages, output_model, budget)
        except TimeoutError as error:
            raise LLMError(f"{task}: chat request failed (deadline exceeded)") from error

    # --- Real mode ------------------------------------------------------------------

    async def _complete_real[OutputT: BaseModel](
        self,
        task: str,
        messages: Sequence[ChatMessage],
        output_model: type[OutputT],
        budget: Budget,
    ) -> OutputT:
        reply = await self._send_with_retries(
            task, messages, output_model, self.model_plans(), budget
        )
        try:
            return await self._parse_or_mark(task, reply, output_model)
        except LLMError:
            logger.warning("%s: the answer did not match the schema; asking once more", task)
        # One more attempt on the model that answered: no retries, no fallback.
        once_more = ModelPlan(reply.plan.model, 1, reply.plan.is_fallback)
        reply = await self._send_with_retries(task, messages, output_model, [once_more], budget)
        return await self._parse_or_mark(task, reply, output_model)

    async def _parse_or_mark[OutputT: BaseModel](
        self, task: str, reply: ProviderReply, output_model: type[OutputT]
    ) -> OutputT:
        try:
            content = first_message_content(task, reply.response)
            return parse_structured_answer(task, content, output_model)
        except LLMError:
            # The call worked and was paid for; its row records the unusable answer.
            await record_invalid_output(reply.call_id)
            raise

    async def _send_with_retries(
        self,
        task: str,
        messages: Sequence[ChatMessage],
        output_model: type[BaseModel],
        plans: Sequence[ModelPlan],
        budget: Budget,
    ) -> ProviderReply:
        last_error: Exception | None = None
        for plan in plans:
            for try_number in range(1, plan.attempts + 1):
                wait = self._backoff(try_number - 1) if try_number > 1 else 0.0
                if budget.started_any and budget.remaining() - wait < MIN_ATTEMPT_S:
                    raise out_of_time(task, last_error)
                if wait:
                    await self._sleep(wait)
                await check_daily_budget(self.settings)
                budget.started_any = True
                try:
                    return await self._send_once(task, messages, output_model, plan, budget)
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
        budget: Budget,
    ) -> ProviderReply:
        # Imported here, not at module level: mock mode, the tests and CI never need it.
        import litellm

        call_id = uuid4()
        attempt = next(budget.attempts)
        remaining = max(0.0, budget.remaining())
        read_timeout = min(self.settings.llm_timeout_s, remaining)
        started = time.perf_counter()
        attempt_limit = self.settings.llm_timeout_s + ATTEMPT_GRACE_S
        wall_clock = asyncio.timeout(min(attempt_limit, remaining))
        try:
            async with wall_clock:
                response = await litellm.acompletion(
                    model=plan.model,
                    messages=[dict(message) for message in messages],
                    response_format=response_format_for(output_model),
                    api_key=self._api_key(),
                    timeout=read_timeout,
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
        except (TimeoutError, asyncio.CancelledError) as error:
            # LiteLLM was cancelled mid-call, so its failure hook never ran: log it here.
            if isinstance(error, asyncio.CancelledError) or wall_clock.expired():
                capped_by_deadline = remaining < attempt_limit
                cut_off = CutOffAttempt(task, plan, attempt, call_id, started, capped_by_deadline)
                await record_call(cut_off.record(wall_clock, budget.call_deadline))
            raise
        return ProviderReply(response=response, call_id=call_id, plan=plan)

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


@dataclass(frozen=True)
class CutOffAttempt:
    """An attempt our own clock stopped: LiteLLM never reports it, so we log it."""

    task: str
    plan: ModelPlan
    attempt: int
    call_id: UUID
    started: float
    capped_by_deadline: bool  # the attempt's wall clock was the time left, not LLM_TIMEOUT_S

    def record(self, wall_clock: asyncio.Timeout, call_deadline: asyncio.Timeout) -> LLMCallRecord:
        timed_out = wall_clock.expired() or call_deadline.expired()
        if call_deadline.expired() or (wall_clock.expired() and self.capped_by_deadline):
            error_type = "DeadlineExceeded"
        elif wall_clock.expired():
            error_type = "AttemptTimeout"
        else:
            error_type = "Cancelled"  # cancelled from outside, e.g. the server shutting down
        return LLMCallRecord(
            id=self.call_id,
            purpose=purpose_for_task(self.task),
            model_requested=self.plan.model,
            status="timeout" if timed_out else "error",
            error_type=error_type,
            latency_ms=elapsed_ms(self.started, time.perf_counter()),
            ticket_id=current_ticket_id(),
            attempt=self.attempt,
            fallback_used=self.plan.is_fallback,
        )


def out_of_time(task: str, last_error: Exception | None) -> LLMError:
    reason = f"{type(last_error).__name__}, " if last_error else ""
    return LLMError(f"{task}: chat request failed ({reason}deadline exceeded)")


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
