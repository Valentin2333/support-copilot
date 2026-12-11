"""Test doubles for the agent: fixed policy hits and a scriptable mock-mode chat."""

from collections.abc import Callable, Sequence

from pydantic import BaseModel

from app.config import Settings
from app.llm.chat import ChatClient, ChatMessage, LLMError
from app.rag.search import PolicyHit

POLICY_HITS = [
    PolicyHit(
        chunk_id="shipping-and-delivery#tracking-your-order",
        doc_slug="shipping-and-delivery",
        doc_title="Shipping and delivery",
        heading="Shipping and delivery > Tracking your order",
        content="You get an email with a tracking link as soon as your order leaves.",
        content_hash="hash-tracking",
        score=0.42,
    ),
    PolicyHit(
        chunk_id="refund-policy#how-a-refund-is-approved",
        doc_slug="refund-policy",
        doc_title="Refund policy",
        heading="Refund policy > How a refund is approved",
        content="A member of our support team reviews every refund request.",
        content_hash="hash-refund",
        score=0.31,
    ),
]


async def fixed_search(query: str, k: int) -> list[PolicyHit]:
    return POLICY_HITS[:k]


class ScriptedChat:
    """Mock-mode chat that can override or fail individual tasks."""

    def __init__(
        self,
        overrides: dict[str, Callable[[], BaseModel]] | None = None,
        fail_on: str | None = None,
    ) -> None:
        self.mock_client = ChatClient(Settings(llm_mock=True))
        self.overrides = overrides or {}
        self.fail_on = fail_on
        self.calls: list[str] = []

    async def complete[OutputT: BaseModel](
        self,
        *,
        task: str,
        messages: Sequence[ChatMessage],
        output_model: type[OutputT],
        mock: Callable[[], OutputT],
    ) -> OutputT:
        self.calls.append(task)
        if task == self.fail_on:
            raise LLMError(f"{task}: chat request failed (Timeout)")
        if task in self.overrides:
            return output_model.model_validate(self.overrides[task]().model_dump())
        return await self.mock_client.complete(
            task=task, messages=messages, output_model=output_model, mock=mock
        )
