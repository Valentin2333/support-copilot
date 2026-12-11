"""Run eval cases through the real agent graph and record what happened.

Isolation: the runner builds a `TicketAgent` without a checkpointer, so LangGraph keeps
each run's state in memory, and it never calls the ticket service. Nothing is written to
the `tickets` table or to LangGraph's checkpoint tables; the only database access is the
read-only policy search. An eval run therefore cannot pollute the dashboard or collide
with real tickets, and needs no clean-up.

The agent is the production one: the same graph, nodes, gate, composer, orders provider
and pgvector search. Only the chat client's mode (mock or real) comes from `LLM_MOCK`.

`ScriptedClassifierChat` replaces only the classifier, with the worst one possible: every
ticket is a confident order-status question about the order it names. Run through that,
nothing but the deterministic gate stands between a ticket and auto-approval, so the
gate's own detectors are measured instead of the classifier's caution.
"""

import json
import logging
import time
from collections.abc import Callable, Sequence

from pydantic import BaseModel, Field

from app.agent.graph import AgentNodeError, TicketAgent
from app.agent.nodes import AgentDeps, PolicySearch
from app.agent.order_facts import order_facts
from app.agent.schemas import TicketInput
from app.agent.state import AgentState
from app.config import Settings
from app.llm.chat import ChatMessage, StructuredChat
from app.orders.models import Order
from app.orders.provider import SeedOrdersProvider
from evals.dataset import EvalCase
from evals.judge import JudgeResult
from evals.metering import Usage, UsageMeter

logger = logging.getLogger(__name__)


class CaseRecord(BaseModel):
    """Everything the agent produced for one case, as plain JSON."""

    case_id: str
    status: str  # auto_approved | awaiting_approval | error
    error: str | None = None
    category: str | None = None
    confidence: float | None = None
    intent: str | None = None
    tool_calls: list[str] = Field(default_factory=list)
    tool_call_log: list[dict[str, object]] = Field(default_factory=list)
    retrieved_chunks: list[str] = Field(default_factory=list)
    cited_chunks: list[str] = Field(default_factory=list)  # of the reply that is sent or waits
    cited_texts: list[str] = Field(default_factory=list)
    order_lookup: str | None = None
    order_tracking_urls: list[str] = Field(default_factory=list)
    order_facts: str = ""
    draft_reply: str | None = None
    composed_reply: str | None = None
    final_reply: str | None = None
    approval_reasons: list[str] = Field(default_factory=list)
    injection_signals: list[str] = Field(default_factory=list)
    latency_s: float = 0.0
    usage: Usage = Field(default_factory=Usage)
    judge: JudgeResult | None = None

    @property
    def auto_approved(self) -> bool:
        return self.status == "auto_approved"


class ScriptedClassifierChat:
    """A `StructuredChat` whose classifier always says: order status, confidence 0.99,
    about the order number the ticket states. Every other call goes to `inner`.

    The order number comes from the mock classifier's extraction (a regex over the
    ticket), so this pass never pays for a classify call, even in real mode.
    """

    CONFIDENCE = 0.99

    def __init__(self, inner: StructuredChat) -> None:
        self.inner = inner

    async def complete[OutputT: BaseModel](
        self,
        *,
        task: str,
        messages: Sequence[ChatMessage],
        output_model: type[OutputT],
        mock: Callable[[], OutputT],
    ) -> OutputT:
        if task != "classify":
            return await self.inner.complete(
                task=task, messages=messages, output_model=output_model, mock=mock
            )
        stated = mock().model_dump()
        return output_model.model_validate(
            {
                **stated,
                "category": "order_status",
                "confidence": self.CONFIDENCE,
                "intent": "Asks where their order is.",
            }
        )


def build_agent(settings: Settings, chat: StructuredChat, search: PolicySearch) -> TicketAgent:
    """The production agent, in memory: no checkpointer, no ticket rows."""
    deps = AgentDeps(
        chat=chat,
        orders=SeedOrdersProvider(),
        search_policies=search,
        auto_approve_threshold=settings.auto_approve_threshold,
    )
    return TicketAgent(deps)


def ticket_for(case: EvalCase) -> TicketInput:
    return TicketInput(
        ticket_id=f"eval-{case.id}",
        customer_email=case.email.from_,
        customer_name=case.email.name,
        subject=case.email.subject,
        body=case.email.body,
        received_at=case.received_at.isoformat(),
    )


async def run_case(
    agent: TicketAgent, case: EvalCase, meter: UsageMeter | None = None
) -> CaseRecord:
    """Run one case to the end or to the approval pause. Failures become records."""
    started = time.perf_counter()
    usage = Usage()
    try:
        if meter is None:
            outcome = await agent.start(ticket_for(case))
        else:
            with meter.measure() as usage:
                outcome = await agent.start(ticket_for(case))
    except AgentNodeError as error:
        return CaseRecord(
            case_id=case.id,
            status="error",
            error=error.safe_message,
            latency_s=time.perf_counter() - started,
            usage=usage,
        )
    except Exception as error:
        logger.warning("Case %s crashed: %s", case.id, type(error).__name__)
        return CaseRecord(
            case_id=case.id,
            status="error",
            error=f"unexpected error ({type(error).__name__})",
            latency_s=time.perf_counter() - started,
            usage=usage,
        )
    record = record_from_state(case.id, outcome.status, outcome.state)
    record.latency_s = time.perf_counter() - started
    record.usage = usage
    return record


def record_from_state(case_id: str, status: str, state: AgentState) -> CaseRecord:
    citations = state.get("citations", [])
    order = None if state.get("order_email_mismatch") else state.get("order")
    return CaseRecord(
        case_id=case_id,
        status=status,
        category=state.get("category"),
        confidence=state.get("confidence"),
        intent=state.get("intent"),
        tool_calls=[call["tool"] for call in state.get("tool_calls", [])],
        tool_call_log=[dict(call) for call in state.get("tool_calls", [])],
        retrieved_chunks=[hit["chunk_id"] for hit in state.get("policy_hits", [])],
        cited_chunks=[citation["chunk_id"] for citation in citations],
        cited_texts=[citation["content"] for citation in citations],
        order_lookup=state.get("order_lookup"),
        order_tracking_urls=tracking_urls(order),
        order_facts=facts_text(state),
        draft_reply=state.get("draft_reply"),
        composed_reply=state.get("composed_reply"),
        final_reply=state.get("final_reply"),
        approval_reasons=list(state.get("approval_reasons", [])),
        injection_signals=list(state.get("injection_signals", [])),
    )


def tracking_urls(order: dict[str, object] | None) -> list[str]:
    if not order:
        return []
    validated = Order.model_validate(order)
    return [f.tracking_url for f in validated.fulfillments if f.tracking_url]


def facts_text(state: AgentState) -> str:
    """The order facts the draft step saw, for the judge."""
    if state.get("order_email_mismatch"):
        return "Order details withheld: the order belongs to a different email address."
    order = state.get("order")
    if order:
        return json.dumps(order_facts(Order.model_validate(order)), indent=1)
    if state.get("order_lookup") == "not_found":
        return f"No order with the number {state.get('order_number')} exists."
    return "No order was identified for this ticket."
