"""The daily LLM budget without a database: the check, and that chat and embedding calls
in real mode never reach the provider once it is reached. Costs are simulated with a fake
ledger; nothing here calls a model."""

import asyncio
import random
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
import pytest_asyncio
from pydantic import SecretStr

from app.agent.graph import failure_reason, safe_error_message
from app.agent.schemas import TicketClassification
from app.config import Settings
from app.dashboard.routes import budget_reached
from app.llm import daily_budget
from app.llm.chat import ChatClient, LLMError, ProviderReply
from app.llm.daily_budget import (
    UNPRICED_CALL_ESTIMATE_USD,
    DailyBudgetReached,
    DailyBudgetUnknown,
    DailySpend,
    check_daily_budget,
    is_budget_reached,
    next_budget_reset,
    unmetered,
)
from app.llm.embeddings import embed_texts

FAKE_KEY = "sk-test-not-a-real-key"


def real_settings(**changes: Any) -> Settings:
    values: dict[str, Any] = {
        "app_env": "test",
        "llm_mock": False,
        "openrouter_api_key": SecretStr(FAKE_KEY),
        "llm_daily_budget_usd": 1.0,
        "llm_max_retries": 2,
    }
    return Settings(**(values | changes))


class FakeLedger:
    """Today's spend, scripted per read."""

    def __init__(self, *spends: DailySpend, fail: bool = False) -> None:
        self.spends = list(spends)
        self.reads = 0
        self.fail = fail

    async def spent_today(self) -> DailySpend:
        self.reads += 1
        if self.fail:
            raise ConnectionError("database is down")
        return self.spends[min(self.reads, len(self.spends)) - 1]


def spend(known_usd: float, unpriced_calls: int = 0) -> DailySpend:
    return DailySpend(known_usd=known_usd, unpriced_calls=unpriced_calls)


@pytest_asyncio.fixture
async def ledger() -> AsyncIterator[FakeLedger]:
    """A ledger that is under budget; tests replace its spends."""
    fake = FakeLedger(spend(0.0))
    async with daily_budget.daily_budget(fake):
        yield fake


class ProviderMustNotBeCalled:
    def __init__(self) -> None:
        self.calls = 0

    async def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.calls += 1
        raise AssertionError("the provider was called although the budget is reached")


@pytest.fixture
def provider(monkeypatch: pytest.MonkeyPatch) -> ProviderMustNotBeCalled:
    import litellm

    fake = ProviderMustNotBeCalled()
    monkeypatch.setattr(litellm, "acompletion", fake)
    monkeypatch.setattr(litellm, "aembedding", fake)
    return fake


# --- The check --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_below_the_budget_a_real_call_may_start(ledger: FakeLedger) -> None:
    ledger.spends = [spend(0.99)]

    await check_daily_budget(real_settings())

    assert ledger.reads == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("known", [1.0, 1.5])
async def test_at_or_over_the_budget_a_real_call_is_refused(
    ledger: FakeLedger, known: float
) -> None:
    ledger.spends = [spend(known)]

    with pytest.raises(DailyBudgetReached, match="daily LLM budget reached"):
        await check_daily_budget(real_settings())


@pytest.mark.asyncio
async def test_calls_without_a_known_price_count_at_the_estimate(ledger: FakeLedger) -> None:
    # 0.95 known plus five unpriced calls at 0.01 is exactly the budget.
    ledger.spends = [spend(0.95, unpriced_calls=5)]

    with pytest.raises(DailyBudgetReached):
        await check_daily_budget(real_settings())
    assert spend(0.95, 5).counted_usd == pytest.approx(0.95 + 5 * UNPRICED_CALL_ESTIMATE_USD)


@pytest.mark.asyncio
async def test_a_budget_of_zero_refuses_every_real_call_without_reading_the_spend(
    ledger: FakeLedger,
) -> None:
    with pytest.raises(DailyBudgetReached):
        await check_daily_budget(real_settings(llm_daily_budget_usd=0))
    assert ledger.reads == 0


@pytest.mark.asyncio
async def test_mock_mode_is_never_refused(ledger: FakeLedger) -> None:
    ledger.spends = [spend(500.0)]

    await check_daily_budget(Settings(llm_mock=True, llm_daily_budget_usd=0))

    assert ledger.reads == 0


@pytest.mark.asyncio
async def test_without_a_ledger_a_real_call_is_refused(caplog: pytest.LogCaptureFixture) -> None:
    with pytest.raises(DailyBudgetUnknown):
        await check_daily_budget(real_settings())
    assert "no daily budget ledger is installed" in caplog.text


@pytest.mark.asyncio
async def test_only_an_explicit_opt_out_allows_real_calls_without_a_ledger() -> None:
    """The eval suite and policy ingest log no calls and opt out with `unmetered()`."""
    with unmetered():
        await check_daily_budget(real_settings())
    with pytest.raises(DailyBudgetUnknown):
        await check_daily_budget(real_settings())  # the opt-out ended with the block


@pytest.mark.asyncio
async def test_without_a_ledger_mock_mode_still_works() -> None:
    await check_daily_budget(Settings(llm_mock=True))


@pytest.mark.asyncio
async def test_an_unreadable_spend_refuses_the_call(caplog: pytest.LogCaptureFixture) -> None:
    async with daily_budget.daily_budget(FakeLedger(fail=True)):
        with pytest.raises(DailyBudgetUnknown, match="could not be checked"):
            await check_daily_budget(real_settings())
    assert "Could not read today's LLM spend: ConnectionError" in caplog.text
    assert "database is down" not in caplog.text


def test_the_ticket_error_says_why_it_failed() -> None:
    assert safe_error_message(DailyBudgetReached()) == (
        "daily LLM budget reached (resets at 00:00 UTC)"
    )
    assert safe_error_message(DailyBudgetUnknown()) == "daily LLM budget could not be checked"


def test_only_a_reached_budget_is_a_machine_readable_failure_reason() -> None:
    assert failure_reason(DailyBudgetReached()) == "llm_budget"
    assert failure_reason(DailyBudgetUnknown()) is None  # the database, not the budget
    assert failure_reason(LLMError("classify: chat request failed (Timeout)")) is None


def test_the_budget_resets_at_the_next_midnight_utc() -> None:
    assert next_budget_reset(datetime(2026, 12, 12, 23, 59, tzinfo=UTC)) == datetime(
        2026, 12, 13, tzinfo=UTC
    )
    assert next_budget_reset(datetime(2026, 12, 13, 0, 0, tzinfo=UTC)) == datetime(
        2026, 12, 14, tzinfo=UTC
    )


def test_reached_as_the_dashboard_sees_it() -> None:
    assert is_budget_reached(real_settings(), spend(1.0)) is True
    assert is_budget_reached(real_settings(), spend(0.5)) is False
    assert is_budget_reached(Settings(llm_mock=True), spend(9.0)) is False
    assert budget_reached(real_settings(), None) is None  # the spend could not be read
    assert budget_reached(Settings(llm_mock=True), None) is False


# --- Chat and embedding calls in real mode --------------------------------------------


def classification() -> TicketClassification:
    return TicketClassification(
        category="order_status", confidence=0.9, order_number="1042", intent="Where is it?"
    )


@pytest.mark.asyncio
async def test_a_chat_call_never_reaches_the_provider_once_the_budget_is_reached(
    ledger: FakeLedger, provider: ProviderMustNotBeCalled
) -> None:
    ledger.spends = [spend(1.0)]
    client = ChatClient(real_settings())

    with pytest.raises(DailyBudgetReached):
        await client.complete(
            task="classify",
            messages=[{"role": "user", "content": "Where is #1042?"}],
            output_model=TicketClassification,
            mock=classification,
        )

    assert provider.calls == 0


@pytest.mark.asyncio
async def test_each_retry_checks_the_budget_again(
    ledger: FakeLedger, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Under budget for the first attempt, which times out; reached before the retry."""
    ledger.spends = [spend(0.5), spend(1.0)]
    attempts = 0

    async def timing_out(*args: Any, **kwargs: Any) -> Any:
        nonlocal attempts
        attempts += 1
        raise TimeoutError

    async def no_wait(seconds: float) -> None:
        await asyncio.sleep(0)

    client = ChatClient(real_settings(), sleep=no_wait, rng=random.Random(1))  # noqa: S311
    monkeypatch.setattr(client, "_send_once", timing_out)

    with pytest.raises(DailyBudgetReached):
        await client.complete(
            task="classify",
            messages=[{"role": "user", "content": "Where is #1042?"}],
            output_model=TicketClassification,
            mock=classification,
        )

    assert attempts == 1
    assert ledger.reads == 2


@pytest.mark.asyncio
async def test_the_fallback_model_checks_the_budget_before_its_attempt(
    ledger: FakeLedger, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No retries on the main model; its one attempt times out, and the budget is reached
    before the fallback model's attempt."""
    ledger.spends = [spend(0.5), spend(1.0)]
    models: list[str] = []

    async def timing_out(task: str, messages: Any, output_model: Any, plan: Any, budget: Any):
        models.append(plan.model)
        raise TimeoutError

    settings = real_settings(llm_max_retries=0, llm_fallback_model="openrouter/test/fallback")
    client = ChatClient(settings)
    monkeypatch.setattr(client, "_send_once", timing_out)

    with pytest.raises(DailyBudgetReached):
        await client.complete(
            task="classify",
            messages=[{"role": "user", "content": "Where is #1042?"}],
            output_model=TicketClassification,
            mock=classification,
        )

    assert models == [settings.llm_model]  # the fallback never started
    assert ledger.reads == 2


@pytest.mark.asyncio
async def test_the_second_try_after_an_unusable_answer_checks_the_budget(
    ledger: FakeLedger, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger.spends = [spend(0.5), spend(1.0)]
    attempts = 0

    async def unusable(
        task: str, messages: Any, output_model: Any, plan: Any, budget: Any
    ) -> ProviderReply:
        nonlocal attempts
        attempts += 1
        message = SimpleNamespace(content="not json at all")
        response = SimpleNamespace(choices=[SimpleNamespace(message=message)])
        return ProviderReply(response=response, call_id=uuid4(), plan=plan)

    client = ChatClient(real_settings())
    monkeypatch.setattr(client, "_send_once", unusable)

    with pytest.raises(DailyBudgetReached):
        await client.complete(
            task="classify",
            messages=[{"role": "user", "content": "Where is #1042?"}],
            output_model=TicketClassification,
            mock=classification,
        )

    assert attempts == 1
    assert ledger.reads == 2


@pytest.mark.asyncio
async def test_an_embedding_call_never_reaches_the_provider_once_the_budget_is_reached(
    ledger: FakeLedger, provider: ProviderMustNotBeCalled
) -> None:
    ledger.spends = [spend(2.0)]

    with pytest.raises(DailyBudgetReached):
        await embed_texts(["Where is my order?"], real_settings())

    assert provider.calls == 0
