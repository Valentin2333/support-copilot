"""Retries, backoff, fallback, timeouts and the call log of real-mode chat calls.

These run the real LiteLLM pipeline, callbacks included, with LiteLLM's `mock_response`
injected per attempt: no key, no network, no money. Each scripted attempt either answers
with a string or raises a LiteLLM exception, exactly as a provider failure would arrive.
The backoff sleeps go to a fake clock, so nothing really waits. Rows go to a list.

The deadline tests use a fake clock that the "provider" advances, or a provider that
never answers, to prove that a call ends on time and that the cut-off attempt is logged.
"""

import asyncio
import importlib
import math
import os
import random
import time
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import datetime
from types import ModuleType, SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from pydantic import SecretStr

from app.agent.schemas import TicketClassification
from app.config import Settings
from app.llm import chat
from app.llm.call_log import (
    INVALID_OUTPUT_ERROR,
    LLMCallRecord,
    llm_call_logging,
    ticket_scope,
)
from app.llm.chat import ChatClient, ChatMessage, LLMError

# The provider is faked here; these tests exercise real-mode code without a spend ledger.
pytestmark = pytest.mark.usefixtures("unmetered_llm")

FAKE_KEY = "sk-test-not-a-real-key"
MAIN_MODEL = "openrouter/test/main"
FALLBACK_MODEL = "openrouter/test/fallback"
# Ticket text that must never reach the log.
SECRET_TEXT = "Order #1042 for jane.doe@example.com, card ending 4242"  # noqa: S105
MESSAGES: list[ChatMessage] = [
    {"role": "system", "content": "Classify."},
    {"role": "user", "content": f"<ticket>{SECRET_TEXT}</ticket>"},
]
VALID = (
    '{"category": "order_status", "confidence": 0.9, "order_number": "1042", '
    '"intent": "Asks where the order is."}'
)


def real_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "app_env": "test",
        "llm_mock": False,
        "openrouter_api_key": SecretStr(FAKE_KEY),
        "llm_fallback_model": None,
        "llm_model": MAIN_MODEL,
        "llm_max_retries": 2,
        "llm_backoff_base_s": 0.5,
        "llm_backoff_max_s": 8.0,
        "llm_timeout_s": 30.0,
        "llm_call_deadline_s": 90.0,
    }
    return Settings(**(values | overrides))


@pytest.fixture(scope="module")
def litellm() -> ModuleType:
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    return importlib.import_module("litellm")


class ListSink:
    def __init__(self, fail: bool = False) -> None:
        self.calls: list[LLMCallRecord] = []
        self.invalid: set[UUID] = set()
        self.fail = fail

    async def record(self, call: LLMCallRecord) -> None:
        if self.fail:
            raise ConnectionError("database is down")
        self.calls.append(call)

    async def mark_invalid_output(self, call_id: UUID) -> None:
        """Like the SQL UPDATE: marks the row if it is already there."""
        if self.fail:
            raise ConnectionError("database is down")
        self.invalid.add(call_id)
        self.calls = [
            replace(call, status="error", error_type=INVALID_OUTPUT_ERROR)
            if call.id == call_id
            else call
            for call in self.calls
        ]

    def by_attempt(self) -> list[LLMCallRecord]:
        return sorted(self.calls, key=lambda call: call.attempt)


@pytest_asyncio.fixture
async def sink(litellm: ModuleType) -> AsyncIterator[ListSink]:
    from app.llm.litellm_logging import flush_litellm_logging

    collected = ListSink()
    async with llm_call_logging(collected, real_settings()):
        yield collected
        await flush_litellm_logging()


class Script:
    """Replaces `litellm.acompletion`: attempt n gets outcome n as LiteLLM's mock_response."""

    def __init__(self, litellm: ModuleType, outcomes: list[str | Exception]) -> None:
        self.original = litellm.acompletion
        self.outcomes = list(outcomes)
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return await self.original(**kwargs, mock_response=self.outcomes.pop(0))


class FakeClock:
    """Backoff sleeps return at once; `now` moves only when a test (or a sleep) moves it."""

    def __init__(self) -> None:
        self.sleeps: list[float] = []
        self.now = 0.0

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds

    def __call__(self) -> float:
        return self.now


def errors(litellm: ModuleType) -> SimpleNamespace:
    def make(cls: type[Exception]) -> Exception:
        return cls(message="provider said no", llm_provider="openrouter", model="test")  # type: ignore[call-arg]

    return SimpleNamespace(
        rate_limit=make(litellm.RateLimitError),
        timeout=make(litellm.Timeout),
        server=make(litellm.InternalServerError),
        auth=make(litellm.AuthenticationError),
        bad_request=make(litellm.BadRequestError),
    )


async def classify(
    litellm: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    outcomes: list[str | Exception],
    clock: FakeClock,
    **overrides: Any,
) -> tuple[TicketClassification, Script]:
    from app.llm.litellm_logging import flush_litellm_logging

    script = Script(litellm, outcomes)
    monkeypatch.setattr(litellm, "acompletion", script)
    client = ChatClient(real_settings(**overrides), sleep=clock.sleep, rng=random.Random(7))  # noqa: S311
    try:
        result = await client.complete(
            task="classify",
            messages=MESSAGES,
            output_model=TicketClassification,
            mock=_never,
        )
    finally:
        await flush_litellm_logging()  # success rows arrive from LiteLLM's background queue
    return result, script


# --- Retries and backoff ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_transient_errors_are_retried_with_backoff_and_every_attempt_is_logged(
    litellm: ModuleType, monkeypatch: pytest.MonkeyPatch, sink: ListSink
) -> None:
    error = errors(litellm)
    clock = FakeClock()

    with ticket_scope("ticket-123"):
        result, script = await classify(
            litellm, monkeypatch, [error.rate_limit, error.timeout, VALID], clock
        )

    assert result.category == "order_status"
    assert len(script.calls) == 3
    assert all(call["num_retries"] == 0 for call in script.calls)  # LiteLLM must not retry too
    assert all(call["timeout"] == 30.0 for call in script.calls)
    # Full jitter: retry n waits somewhere in [0, base * 2^(n-1)].
    assert len(clock.sleeps) == 2
    assert 0 <= clock.sleeps[0] <= 0.5
    assert 0 <= clock.sleeps[1] <= 1.0
    rows = sink.by_attempt()
    assert [(row.attempt, row.status, row.error_type) for row in rows] == [
        (1, "error", "RateLimitError"),
        (2, "timeout", "Timeout"),
        (3, "ok", None),
    ]
    assert {row.ticket_id for row in rows} == {"ticket-123"}
    assert {row.purpose for row in rows} == {"classify"}
    assert {row.model_requested for row in rows} == {MAIN_MODEL}
    assert not any(row.fallback_used or row.is_mock for row in rows)
    ok = rows[2]
    assert (ok.prompt_tokens, ok.completion_tokens, ok.total_tokens) == (10, 20, 30)
    assert ok.provider == "openrouter"
    # Nobody knows this model's price: unknown, never a guessed zero.
    assert (ok.cost_usd, ok.cost_source) == (None, None)


@pytest.mark.asyncio
async def test_server_errors_are_retried_too(
    litellm: ModuleType, monkeypatch: pytest.MonkeyPatch, sink: ListSink
) -> None:
    result, script = await classify(
        litellm, monkeypatch, [errors(litellm).server, VALID], FakeClock()
    )

    assert result.confidence == 0.9
    assert len(script.calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["auth", "bad_request"])
async def test_non_retryable_errors_fail_fast_without_fallback(
    litellm: ModuleType, monkeypatch: pytest.MonkeyPatch, sink: ListSink, kind: str
) -> None:
    error = getattr(errors(litellm), kind)
    clock = FakeClock()

    with pytest.raises(
        LLMError, match=rf"classify: chat request failed \({type(error).__name__}\)"
    ):
        await classify(
            litellm, monkeypatch, [error, VALID], clock, llm_fallback_model=FALLBACK_MODEL
        )

    assert clock.sleeps == []
    [row] = sink.calls
    assert (row.status, row.error_type, row.attempt) == ("error", type(error).__name__, 1)


@pytest.mark.asyncio
async def test_retries_exhausted_without_a_fallback_raise_a_safe_error(
    litellm: ModuleType, monkeypatch: pytest.MonkeyPatch, sink: ListSink
) -> None:
    timeout = errors(litellm).timeout
    clock = FakeClock()

    with pytest.raises(LLMError, match=r"^classify: chat request failed \(Timeout\)$") as caught:
        await classify(litellm, monkeypatch, [timeout, timeout, timeout], clock)

    assert "provider said no" not in str(caught.value)
    assert len(clock.sleeps) == 2
    assert [row.status for row in sink.by_attempt()] == ["timeout"] * 3


@pytest.mark.asyncio
async def test_the_fallback_model_gets_one_attempt_after_the_retries(
    litellm: ModuleType, monkeypatch: pytest.MonkeyPatch, sink: ListSink
) -> None:
    timeout = errors(litellm).timeout
    clock = FakeClock()

    result, script = await classify(
        litellm,
        monkeypatch,
        [timeout, timeout, VALID],
        clock,
        llm_max_retries=1,
        llm_fallback_model=FALLBACK_MODEL,
    )

    assert result.category == "order_status"
    assert [call["model"] for call in script.calls] == [MAIN_MODEL, MAIN_MODEL, FALLBACK_MODEL]
    assert len(clock.sleeps) == 1  # between the main model's attempts only
    rows = sink.by_attempt()
    assert [(row.model_requested, row.fallback_used, row.status) for row in rows] == [
        (MAIN_MODEL, False, "timeout"),
        (MAIN_MODEL, False, "timeout"),
        (FALLBACK_MODEL, True, "ok"),
    ]


@pytest.mark.asyncio
async def test_litellm_timeout_errors_are_logged_as_timeouts(
    litellm: ModuleType, monkeypatch: pytest.MonkeyPatch, sink: ListSink
) -> None:
    """LiteLLM's `mock_timeout` waits `timeout` seconds, then raises its own Timeout.

    This checks how LiteLLM's timeout error is classified and logged. It does not prove
    that a provider which never answers is stopped: the deadline tests below do that.
    """
    original = litellm.acompletion

    async def times_out(**kwargs: Any) -> Any:
        return await original(**kwargs, mock_timeout=True)

    monkeypatch.setattr(litellm, "acompletion", times_out)
    client = ChatClient(
        real_settings(llm_timeout_s=0.05, llm_max_retries=0), sleep=FakeClock().sleep
    )

    with pytest.raises(LLMError, match=r"\(Timeout\)"):
        await client.complete(
            task="draft_reply", messages=MESSAGES, output_model=TicketClassification, mock=_never
        )

    [row] = sink.calls
    assert (row.status, row.error_type, row.purpose) == ("timeout", "Timeout", "draft")
    assert row.latency_ms >= 40


# --- The call deadline and the attempt wall clock -----------------------------------------


async def never_answers(**kwargs: Any) -> Any:
    await asyncio.sleep(3600)


def hanging_client(
    litellm: ModuleType, monkeypatch: pytest.MonkeyPatch, **overrides: Any
) -> ChatClient:
    monkeypatch.setattr(litellm, "acompletion", never_answers)
    return ChatClient(real_settings(**overrides), sleep=FakeClock().sleep)


async def complete_classify(client: ChatClient) -> TicketClassification:
    return await client.complete(
        task="classify", messages=MESSAGES, output_model=TicketClassification, mock=_never
    )


@pytest.mark.asyncio
async def test_no_attempt_starts_when_the_deadline_leaves_too_little_time(
    litellm: ModuleType, monkeypatch: pytest.MonkeyPatch, sink: ListSink
) -> None:
    """Each attempt "takes" 4 s on a fake clock; the call has 10 s. A third attempt and
    the fallback would both overrun, so neither is started."""
    clock = FakeClock()
    original = litellm.acompletion
    models: list[str] = []

    async def slow_rate_limited(**kwargs: Any) -> Any:
        models.append(kwargs["model"])
        clock.now += 4.0
        return await original(**kwargs, mock_response=errors(litellm).rate_limit)

    monkeypatch.setattr(litellm, "acompletion", slow_rate_limited)
    settings = real_settings(
        llm_call_deadline_s=10.0, llm_max_retries=5, llm_fallback_model=FALLBACK_MODEL
    )
    client = ChatClient(settings, sleep=clock.sleep, clock=clock, rng=random.Random(7))  # noqa: S311

    with pytest.raises(
        LLMError, match=r"^classify: chat request failed \(RateLimitError, deadline exceeded\)$"
    ):
        await complete_classify(client)

    assert models == [MAIN_MODEL, MAIN_MODEL]  # 2 of 6 main attempts, no fallback
    assert clock.now <= 10.0
    assert [row.status for row in sink.by_attempt()] == ["error", "error"]


@pytest.mark.asyncio
async def test_a_provider_that_never_answers_is_stopped_at_the_deadline_and_logged(
    litellm: ModuleType, monkeypatch: pytest.MonkeyPatch, sink: ListSink
) -> None:
    client = hanging_client(
        litellm, monkeypatch, llm_call_deadline_s=0.3, llm_fallback_model=FALLBACK_MODEL
    )
    started = time.perf_counter()

    with ticket_scope("ticket-slow"), pytest.raises(LLMError, match="deadline exceeded"):
        await complete_classify(client)

    assert time.perf_counter() - started < 1.0
    [row] = sink.calls  # LiteLLM never saw the attempt end: this row is ours
    assert (row.status, row.error_type, row.attempt) == ("timeout", "DeadlineExceeded", 1)
    assert (row.ticket_id, row.model_requested, row.purpose) == (
        "ticket-slow",
        MAIN_MODEL,
        "classify",
    )
    assert 250 <= row.latency_ms < 1000


@pytest.mark.asyncio
async def test_the_call_deadline_cuts_off_an_attempt_even_if_the_budget_looks_large(
    litellm: ModuleType, monkeypatch: pytest.MonkeyPatch, sink: ListSink
) -> None:
    """A clock that claims plenty of time is left: only asyncio's real deadline stops it."""
    readings = iter([0.0])
    client = hanging_client(litellm, monkeypatch, llm_call_deadline_s=0.3)
    client._clock = lambda: next(readings, -100.0)

    with pytest.raises(LLMError, match=r"^classify: chat request failed \(deadline exceeded\)$"):
        await complete_classify(client)

    [row] = sink.calls
    assert (row.status, row.error_type) == ("timeout", "DeadlineExceeded")


@pytest.mark.asyncio
async def test_each_attempt_has_a_hard_wall_clock(
    litellm: ModuleType, monkeypatch: pytest.MonkeyPatch, sink: ListSink
) -> None:
    """LiteLLM's timeout is only an HTTP read timeout; a hang past it is cut off by ours."""
    monkeypatch.setattr(chat, "ATTEMPT_GRACE_S", 0.05)
    client = hanging_client(litellm, monkeypatch, llm_timeout_s=0.05, llm_max_retries=1)
    started = time.perf_counter()

    with pytest.raises(LLMError, match=r"^classify: chat request failed \(TimeoutError\)$"):
        await complete_classify(client)

    assert time.perf_counter() - started < 1.0
    rows = sink.by_attempt()
    assert [(row.attempt, row.status, row.error_type) for row in rows] == [
        (1, "timeout", "AttemptTimeout"),
        (2, "timeout", "AttemptTimeout"),
    ]


@pytest.mark.asyncio
async def test_a_cancelled_call_logs_its_attempt(
    litellm: ModuleType, monkeypatch: pytest.MonkeyPatch, sink: ListSink
) -> None:
    client = hanging_client(litellm, monkeypatch)
    task = asyncio.create_task(complete_classify(client))
    await asyncio.sleep(0.05)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    [row] = sink.calls
    assert (row.status, row.error_type) == ("error", "Cancelled")


# --- Structured output validation --------------------------------------------------------


@pytest.mark.asyncio
async def test_an_invalid_answer_gets_one_more_try(
    litellm: ModuleType, monkeypatch: pytest.MonkeyPatch, sink: ListSink
) -> None:
    result, script = await classify(litellm, monkeypatch, ["not json", VALID], FakeClock())

    assert result.order_number == "1042"
    assert len(script.calls) == 2
    first, second = sink.by_attempt()
    # The paid-for but unusable answer is logged as an error, not as a success.
    assert (first.attempt, first.status, first.error_type) == (1, "error", INVALID_OUTPUT_ERROR)
    assert (second.attempt, second.status, second.error_type) == (2, "ok", None)
    assert sink.invalid == {first.id}


@pytest.mark.asyncio
async def test_two_invalid_answers_fail(
    litellm: ModuleType, monkeypatch: pytest.MonkeyPatch, sink: ListSink
) -> None:
    with pytest.raises(LLMError, match="did not match the TicketClassification schema"):
        await classify(litellm, monkeypatch, ['{"category": "teapot"}', "not json"], FakeClock())

    assert len(sink.calls) == 2
    assert {(row.status, row.error_type) for row in sink.calls} == {("error", INVALID_OUTPUT_ERROR)}
    assert sink.invalid == {row.id for row in sink.calls}


@pytest.mark.asyncio
async def test_the_second_try_of_an_invalid_answer_is_a_single_attempt(
    litellm: ModuleType, monkeypatch: pytest.MonkeyPatch, sink: ListSink
) -> None:
    """No retries and no fallback for it, however many the settings allow."""
    clock = FakeClock()

    with pytest.raises(LLMError, match=r"^classify: chat request failed \(RateLimitError\)$"):
        await classify(
            litellm,
            monkeypatch,
            ["not json", errors(litellm).rate_limit, VALID, VALID],
            clock,
            llm_max_retries=2,
            llm_fallback_model=FALLBACK_MODEL,
        )

    assert clock.sleeps == []
    assert [row.model_requested for row in sink.by_attempt()] == [MAIN_MODEL, MAIN_MODEL]


@pytest.mark.asyncio
async def test_invalid_answers_are_marked_without_waiting_for_litellms_queue(
    litellm: ModuleType, monkeypatch: pytest.MonkeyPatch, sink: ListSink
) -> None:
    """The request path never flushes LiteLLM's logging queue; a broken flush changes nothing."""
    from litellm.litellm_core_utils.logging_worker import GLOBAL_LOGGING_WORKER

    async def broken_flush() -> None:
        raise RuntimeError("flush is broken")

    monkeypatch.setattr(GLOBAL_LOGGING_WORKER, "flush", broken_flush)
    monkeypatch.setattr(litellm, "acompletion", Script(litellm, ["not json", VALID]))
    client = ChatClient(real_settings(), sleep=FakeClock().sleep)
    started = time.perf_counter()

    result = await complete_classify(client)

    assert result.category == "order_status"
    assert time.perf_counter() - started < 1.0
    for _ in range(500):  # the success rows arrive from LiteLLM's own worker; wait up to 5 s
        if len(sink.calls) == 2:
            break
        await asyncio.sleep(0.01)
    first, second = sink.by_attempt()
    assert (first.status, first.error_type) == ("error", INVALID_OUTPUT_ERROR)
    assert second.status == "ok"


@pytest.mark.asyncio
async def test_an_invalid_mark_works_whichever_comes_first_the_row_or_the_mark(
    sink: ListSink,
) -> None:
    from app.llm.call_log import record_call, record_invalid_output, take_invalid_output

    def ok_row(call_id: UUID) -> LLMCallRecord:
        return LLMCallRecord(
            id=call_id, purpose="classify", model_requested=MAIN_MODEL, status="ok", latency_ms=5
        )

    row_first = uuid4()
    await record_call(ok_row(row_first))
    await record_invalid_output(row_first)  # the UPDATE marks the existing row
    [row] = sink.calls
    assert (row.status, row.error_type) == ("error", INVALID_OUTPUT_ERROR)

    mark_first = uuid4()
    await record_invalid_output(mark_first)  # no row yet: the callback will ask
    assert take_invalid_output(mark_first) is True
    assert take_invalid_output(mark_first) is False  # answered once, then forgotten


# --- Logging is best-effort and never stores text ------------------------------------------


@pytest.mark.asyncio
async def test_a_failing_log_never_fails_the_call(
    litellm: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    broken = ListSink(fail=True)
    async with llm_call_logging(broken, real_settings()):
        result, _ = await classify(
            litellm, monkeypatch, [errors(litellm).rate_limit, "nope", VALID], FakeClock()
        )
        mock_result = await ChatClient(Settings(llm_mock=True)).complete(
            task="classify",
            messages=MESSAGES,
            output_model=TicketClassification,
            mock=lambda: TicketClassification.model_validate_json(VALID),
        )

    assert result == mock_result


@pytest.mark.asyncio
async def test_no_prompt_or_completion_text_is_logged(
    litellm: ModuleType, monkeypatch: pytest.MonkeyPatch, sink: ListSink
) -> None:
    await classify(litellm, monkeypatch, [errors(litellm).rate_limit, VALID], FakeClock())
    await ChatClient(Settings(llm_mock=True)).complete(
        task="classify",
        messages=MESSAGES,
        output_model=TicketClassification,
        mock=lambda: TicketClassification.model_validate_json(VALID),
    )

    assert len(sink.calls) == 3
    logged = repr(sink.calls)
    for text in (SECRET_TEXT, "jane.doe", "4242", "Asks where the order is", "provider said no"):
        assert text not in logged


@pytest.mark.asyncio
async def test_the_callback_survives_unexpected_input(litellm: ModuleType) -> None:
    from app.llm.litellm_logging import LLMCallCallback

    now = datetime.now()  # LiteLLM passes naive local times
    sink = ListSink()
    async with llm_call_logging(sink, real_settings()):
        await LLMCallCallback().async_log_success_event({"litellm_params": 3}, None, now, now)
        await LLMCallCallback().async_log_failure_event({}, None, now, "not a time")  # type: ignore[arg-type]

    assert len(sink.calls) == 1  # the readable one; the broken one is skipped, not raised
    assert (sink.calls[0].purpose, sink.calls[0].status) == ("other", "ok")


# --- Mock mode --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_mock_calls_are_logged_with_zero_cost_and_estimated_tokens() -> None:
    sink = ListSink()
    async with llm_call_logging(sink, Settings(llm_mock=True)):
        with ticket_scope("6f1c2b8e-0000-4000-8000-000000000001"):
            await ChatClient(Settings(llm_mock=True)).complete(
                task="draft_reply",
                messages=MESSAGES,
                output_model=TicketClassification,
                mock=lambda: TicketClassification.model_validate_json(VALID),
            )

    [row] = sink.calls
    assert row.is_mock
    assert row.tokens_estimated
    assert (row.purpose, row.status, row.provider) == ("draft", "ok", "mock")
    assert (row.cost_usd, row.cost_source) == (0.0, "mock")
    assert row.ticket_id == "6f1c2b8e-0000-4000-8000-000000000001"
    # Characters / 4 of the prompt and of the JSON answer.
    assert row.prompt_tokens == sum(math.ceil(len(m["content"]) / 4) for m in MESSAGES)
    assert row.completion_tokens
    assert row.total_tokens == row.prompt_tokens + row.completion_tokens


@pytest.mark.asyncio
async def test_nothing_is_logged_without_a_sink() -> None:
    """The eval suite and ingest never install one; calls work the same."""
    result = await ChatClient(Settings(llm_mock=True)).complete(
        task="classify",
        messages=MESSAGES,
        output_model=TicketClassification,
        mock=lambda: TicketClassification.model_validate_json(VALID),
    )

    assert result.category == "order_status"


def _never() -> TicketClassification:
    raise AssertionError("mock() must not run in real mode")
