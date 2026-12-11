"""Token and cost accounting for real-model runs.

`ChatClient.complete` returns only the validated answer; it does not expose usage yet
(milestone 5 adds an LLM call log). So that the eval needs no change to the app, the
runner wraps `litellm.acompletion` in this process only and reads the usage of every
response. Mock mode never imports LiteLLM and records nothing.

Cost comes from the response itself when the provider reports it (OpenRouter puts a
`cost` in `usage`), otherwise from LiteLLM's price map. When neither knows the model, the
cost is reported as unknown rather than as zero.
"""

from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from typing import Any

from pydantic import BaseModel


class Usage(BaseModel):
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    calls_without_cost: int = 0  # calls whose cost nobody reported

    def add(self, other: "Usage") -> None:
        self.calls += other.calls
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens
        self.cost_usd += other.cost_usd
        self.calls_without_cost += other.calls_without_cost


class UsageMeter:
    """Collects usage per measured block (one case, or one judge call)."""

    def __init__(self) -> None:
        self._current: Usage | None = None

    def install(self) -> None:
        """Wrap `litellm.acompletion` so every real chat call reports to this meter."""
        import litellm

        original: Callable[..., Awaitable[Any]] = litellm.acompletion

        async def metered(*args: Any, **kwargs: Any) -> Any:
            response = await original(*args, **kwargs)
            self.record(response)
            return response

        litellm.acompletion = metered

    @contextmanager
    def measure(self) -> Iterator[Usage]:
        usage = Usage()
        self._current = usage
        try:
            yield usage
        finally:
            self._current = None

    def record(self, response: Any) -> None:
        if self._current is None:
            return
        usage = getattr(response, "usage", None)
        self._current.calls += 1
        self._current.prompt_tokens += int(getattr(usage, "prompt_tokens", 0) or 0)
        self._current.completion_tokens += int(getattr(usage, "completion_tokens", 0) or 0)
        cost = response_cost(response)
        if cost is None:
            self._current.calls_without_cost += 1
        else:
            self._current.cost_usd += cost


def response_cost(response: Any) -> float | None:
    """The provider's reported cost, else LiteLLM's estimate, else None."""
    reported = getattr(getattr(response, "usage", None), "cost", None)
    if isinstance(reported, int | float):
        return float(reported)
    hidden = getattr(response, "_hidden_params", None) or {}
    estimated = hidden.get("response_cost") if isinstance(hidden, dict) else None
    if isinstance(estimated, int | float):
        return float(estimated)
    return None
