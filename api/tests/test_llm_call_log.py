"""The pieces of the call log that need no database: retry policy, cost, record building
and the Langfuse switch. The LiteLLM callback is fed a faked provider response here."""

import importlib
import importlib.util
import os
import random
from datetime import datetime, timedelta
from types import ModuleType, SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from pydantic import SecretStr

from app.config import Settings
from app.llm import call_log
from app.llm.call_log import METADATA_KEY, as_uuid, estimate_tokens, purpose_for_task
from app.llm.retry import backoff_delay, is_retryable, is_timeout


@pytest.fixture(scope="module")
def litellm() -> ModuleType:
    os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
    return importlib.import_module("litellm")


# --- Retry policy -------------------------------------------------------------------------


def with_status(code: int) -> Exception:
    error = RuntimeError("provider error")
    error.status_code = code  # type: ignore[attr-defined]
    return error


@pytest.mark.parametrize(
    ("error", "retryable"),
    [
        (TimeoutError(), True),
        (ConnectionResetError(), True),
        (with_status(408), True),
        (with_status(429), True),
        (with_status(500), True),
        (with_status(503), True),
        (with_status(400), False),
        (with_status(401), False),
        (with_status(402), False),
        (with_status(404), False),
        (ValueError("bug in our code"), False),
    ],
)
def test_only_transient_errors_are_retryable(error: Exception, retryable: bool) -> None:
    assert is_retryable(error) is retryable


def test_litellm_exceptions_are_classified_by_their_status(litellm: ModuleType) -> None:
    def make(cls: type[Exception]) -> Exception:
        return cls(message="m", llm_provider="openrouter", model="x")  # type: ignore[call-arg]

    assert is_retryable(make(litellm.RateLimitError))
    assert is_retryable(make(litellm.Timeout))
    assert is_retryable(make(litellm.ServiceUnavailableError))
    assert is_retryable(make(litellm.InternalServerError))
    assert not is_retryable(make(litellm.AuthenticationError))
    assert not is_retryable(make(litellm.BadRequestError))
    assert not is_retryable(make(litellm.ContextWindowExceededError))
    assert is_timeout(make(litellm.Timeout))
    assert not is_timeout(make(litellm.RateLimitError))


def wrapped_in_api_connection_error(litellm: ModuleType, cause: Exception | None) -> Exception:
    """What LiteLLM raises: an APIConnectionError (status 500) raised from `cause`."""
    try:
        try:
            if cause is not None:
                raise cause
        finally:
            raise litellm.APIConnectionError(message="m", llm_provider="openrouter", model="x")
    except Exception as error:
        return error
    raise AssertionError("unreachable")


def test_api_connection_errors_are_retried_only_for_real_network_failures(
    litellm: ModuleType,
) -> None:
    import httpx

    request = httpx.Request("POST", "https://openrouter.example/v1")
    network: list[Exception] = [
        httpx.ConnectError("refused", request=request),
        ConnectionResetError(),
    ]
    not_network: list[Exception | None] = [
        None,
        ValueError("bad schema in our request"),
        KeyError("choices"),
    ]

    for cause in network:
        assert is_retryable(wrapped_in_api_connection_error(litellm, cause)), cause
    for other in not_network:
        assert not is_retryable(wrapped_in_api_connection_error(litellm, other)), other


def test_backoff_grows_exponentially_up_to_the_cap_with_jitter_below_it() -> None:
    rng = random.Random(1)  # noqa: S311 - jitter in a test
    for retry, ceiling in [(1, 0.5), (2, 1.0), (3, 2.0), (4, 4.0), (5, 5.0), (9, 5.0)]:
        delays = [backoff_delay(retry, 0.5, 5.0, rng) for _ in range(200)]
        assert all(0 <= delay <= ceiling for delay in delays)
        assert max(delays) > ceiling * 0.8  # spread over the range, not stuck at 0
        assert len(set(delays)) > 100  # jitter: not the same wait every time


# --- Small helpers ------------------------------------------------------------------------


def test_tasks_map_to_purposes() -> None:
    assert [purpose_for_task(t) for t in ("classify", "draft_reply", "judge_reply", "x")] == [
        "classify",
        "draft",
        "judge",
        "other",
    ]


def test_token_estimates_and_ticket_ids() -> None:
    assert estimate_tokens(["abcd", "abcde", ""]) == 3
    assert as_uuid("eval-case-7") is None
    assert as_uuid(None) is None
    some_id = uuid4()
    assert as_uuid(str(some_id)) == some_id


# --- Records from LiteLLM callbacks -------------------------------------------------------

START = datetime(2026, 12, 11, 10, 0, 0)
END = START + timedelta(milliseconds=1234)


def callback_kwargs(model: str, **meta: Any) -> dict[str, Any]:
    details = {"id": str(uuid4()), "purpose": "draft", "model_requested": model, **meta}
    return {
        "model": model,
        "custom_llm_provider": "openrouter",
        "litellm_params": {"metadata": {METADATA_KEY: details}},
    }


def provider_response(cost: float | None = None, header_cost: float | None = None) -> Any:
    usage = SimpleNamespace(prompt_tokens=1000, completion_tokens=100, total_tokens=1100)
    if cost is not None:
        usage.cost = cost
    response = SimpleNamespace(model="anthropic/claude-haiku-5.5", usage=usage)
    headers = {} if header_cost is None else {"llm_provider-x-litellm-response-cost": header_cost}
    response._hidden_params = {"additional_headers": headers}
    return response


def test_success_record_uses_the_provider_reported_cost(litellm: ModuleType) -> None:
    from app.llm.litellm_logging import success_record

    kwargs = callback_kwargs(
        "openrouter/anthropic/claude-haiku-5.5", ticket_id="t-1", attempt=2, fallback_used=True
    )
    record = success_record(kwargs, provider_response(cost=0.00042), START, END)

    assert (record.cost_usd, record.cost_source) == (0.00042, "provider")
    assert (record.prompt_tokens, record.completion_tokens, record.total_tokens) == (
        1000,
        100,
        1100,
    )
    assert record.model_used == "anthropic/claude-haiku-5.5"
    assert record.model_requested == "openrouter/anthropic/claude-haiku-5.5"
    assert (record.ticket_id, record.attempt, record.fallback_used) == ("t-1", 2, True)
    assert (record.status, record.latency_ms, record.provider) == ("ok", 1234, "openrouter")
    assert str(record.id) == kwargs["litellm_params"]["metadata"][METADATA_KEY]["id"]


def test_the_cost_litellm_parsed_from_openrouter_counts_as_provider_cost(
    litellm: ModuleType,
) -> None:
    from app.llm.litellm_logging import success_record

    kwargs = callback_kwargs("openrouter/anthropic/claude-haiku-5.5")
    record = success_record(kwargs, provider_response(header_cost=0.0007), START, END)

    assert (record.cost_usd, record.cost_source) == (0.0007, "provider")


def test_without_a_reported_cost_the_price_map_is_used_if_it_knows_the_model(
    litellm: ModuleType,
) -> None:
    from app.llm.litellm_logging import success_record

    record = success_record(callback_kwargs("gpt-4o-mini"), provider_response(), START, END)

    prices = litellm.model_cost["gpt-4o-mini"]
    expected = 1000 * prices["input_cost_per_token"] + 100 * prices["output_cost_per_token"]
    assert record.cost_source == "price_map"
    assert record.cost_usd == pytest.approx(expected)


def test_an_unknown_price_stays_unknown_not_zero(litellm: ModuleType) -> None:
    from app.llm.litellm_logging import success_record

    # LiteLLM's own cost_per_token answers (0.0, 0.0) for this model; we must not.
    record = success_record(
        callback_kwargs("openrouter/anthropic/claude-haiku-5.5"), provider_response(), START, END
    )

    assert (record.cost_usd, record.cost_source) == (None, None)


def test_failure_record_keeps_the_class_name_only(litellm: ModuleType) -> None:
    from app.llm.litellm_logging import failure_record

    error = litellm.RateLimitError(
        message="429: slow down, your prompt was 'jane.doe@example.com'",
        llm_provider="openrouter",
        model="x",
    )
    kwargs = {**callback_kwargs("openrouter/x"), "exception": error}
    record = failure_record(kwargs, START, END)

    assert (record.status, record.error_type) == ("error", "RateLimitError")
    assert "jane.doe" not in repr(record)
    assert record.cost_usd is None
    assert record.prompt_tokens is None


# --- Langfuse -------------------------------------------------------------------------------


LANGFUSE: dict[str, Any] = {
    "langfuse_public_key": SecretStr("pk-lf-test"),
    "langfuse_secret_key": SecretStr("sk-lf-test"),
    "langfuse_host": "https://langfuse.example",
}


@pytest.fixture
def clean_langfuse(litellm: ModuleType, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.setattr(litellm, "success_callback", [])
    monkeypatch.setattr(litellm, "failure_callback", [])
    for name in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_HOST"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(call_log, "_logger_metadata", {})
    return litellm


@pytest.mark.parametrize(
    "settings",
    [
        Settings(
            llm_mock=False,
            app_env="development",
            langfuse_public_key=None,
            langfuse_secret_key=None,
            langfuse_host=None,
        ),  # not configured
        Settings(llm_mock=False, app_env="test", **LANGFUSE),  # never in tests or CI
        Settings(llm_mock=True, app_env="development", **LANGFUSE),  # never in mock mode
    ],
)
def test_langfuse_stays_off(clean_langfuse: ModuleType, settings: Settings) -> None:
    from app.llm.litellm_logging import enable_langfuse

    assert enable_langfuse(settings) is False
    assert clean_langfuse.success_callback == []
    assert "LANGFUSE_PUBLIC_KEY" not in os.environ


def test_langfuse_without_its_package_warns_and_stays_off(
    clean_langfuse: ModuleType, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from app.llm import litellm_logging

    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)

    enabled = litellm_logging.enable_langfuse(
        Settings(llm_mock=False, app_env="development", **LANGFUSE)
    )

    assert enabled is False
    assert clean_langfuse.success_callback == []
    assert "langfuse package is not installed" in caplog.text


def test_langfuse_is_added_to_litellm_callbacks_when_configured(
    clean_langfuse: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.llm import litellm_logging

    monkeypatch.setattr(importlib.util, "find_spec", lambda name: object())
    settings = Settings(llm_mock=False, app_env="development", **LANGFUSE)

    assert litellm_logging.enable_langfuse(settings) is True
    assert litellm_logging.enable_langfuse(settings) is True  # idempotent

    assert clean_langfuse.success_callback == ["langfuse"]
    assert clean_langfuse.failure_callback == ["langfuse"]
    assert os.environ["LANGFUSE_HOST"] == "https://langfuse.example"


def test_langfuse_gets_a_masking_function_so_no_error_text_leaves(
    clean_langfuse: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.llm import litellm_logging

    monkeypatch.setattr(importlib.util, "find_spec", lambda name: object())
    assert "langfuse_masking_function" not in call_log.litellm_metadata(
        call_id=uuid4(), purpose="classify", model_requested="m"
    )

    litellm_logging.enable_langfuse(Settings(llm_mock=False, app_env="development", **LANGFUSE))
    metadata = call_log.litellm_metadata(call_id=uuid4(), purpose="classify", model_requested="m")

    mask = metadata["langfuse_masking_function"]
    assert callable(mask)
    assert mask("Invalid request: customer wrote 'refund me now'") == "[redacted]"
    assert metadata["mask_input"] is True
    assert metadata["mask_output"] is True
