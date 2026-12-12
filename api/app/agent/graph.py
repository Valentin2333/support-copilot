"""The support agent as a LangGraph state graph, and `TicketAgent`, the way to run it.

    START -> classify -> (lookup_order) -> search_policies -> draft_reply -> compose_reply
          -> policy_gate -> human_approval (interrupt) -> finalize -> END
                         \\-> finalize (auto-approve: sends the composed reply) ---^

`lookup_order` runs when the ticket states an order number or its category needs an
order. `human_approval` runs whenever the policy gate returns at least one reason.

Each ticket is one LangGraph thread (thread_id = ticket id). With a Postgres
checkpointer the paused state survives restarts: `resume` can run in another process.
"""

import logging
from collections.abc import Awaitable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Protocol, cast

import psycopg
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphBubbleUp
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from app.agent.nodes import AgentDeps, AgentNodes, route_after_classify, route_after_gate
from app.agent.schemas import FailureReason, HumanDecision, ResumePayload, TicketInput
from app.agent.state import AgentState, initial_state
from app.llm.chat import LLMError
from app.llm.daily_budget import DailyBudgetError, DailyBudgetReached
from app.llm.embeddings import EmbeddingError

logger = logging.getLogger(__name__)

AgentGraph = CompiledStateGraph[AgentState, None, AgentState, AgentState]
OutcomeStatus = Literal["awaiting_approval", "auto_approved", "approved", "rejected"]


class Node(Protocol):
    # LangGraph matches nodes by this exact signature, parameter name included.
    def __call__(self, state: AgentState) -> Awaitable[AgentState]: ...


class AgentNodeError(RuntimeError):
    """A node failed. `safe_message` can be stored and shown; details are in the log."""

    def __init__(
        self, node: str, safe_message: str, failure_reason: FailureReason | None = None
    ) -> None:
        super().__init__(f"{node}: {safe_message}")
        self.node = node
        self.safe_message = f"{node} failed: {safe_message}"
        self.failure_reason = failure_reason  # machine-readable; stored with the ticket


class NotAwaitingApproval(RuntimeError):
    """`resume` was called for a ticket whose graph is not paused for approval."""


@dataclass(frozen=True)
class AgentOutcome:
    status: OutcomeStatus
    state: AgentState


def build_agent_graph(deps: AgentDeps, checkpointer: BaseCheckpointSaver[str]) -> AgentGraph:
    nodes = AgentNodes(deps)
    builder = StateGraph(AgentState)
    builder.add_node("classify", guarded("classify", nodes.classify))
    builder.add_node("lookup_order", guarded("lookup_order", nodes.lookup_order))
    builder.add_node("search_policies", guarded("search_policies", nodes.search_policies))
    builder.add_node("draft_reply", guarded("draft_reply", nodes.draft_reply))
    builder.add_node("compose_reply", guarded("compose_reply", nodes.compose_reply))
    builder.add_node("policy_gate", guarded("policy_gate", nodes.policy_gate))
    builder.add_node("human_approval", guarded("human_approval", nodes.human_approval))
    builder.add_node("finalize", guarded("finalize", nodes.finalize))

    builder.add_edge(START, "classify")
    builder.add_conditional_edges(
        "classify", route_after_classify, ["lookup_order", "search_policies"]
    )
    builder.add_edge("lookup_order", "search_policies")
    builder.add_edge("search_policies", "draft_reply")
    builder.add_edge("draft_reply", "compose_reply")
    builder.add_edge("compose_reply", "policy_gate")
    builder.add_conditional_edges("policy_gate", route_after_gate, ["human_approval", "finalize"])
    builder.add_edge("human_approval", "finalize")
    builder.add_edge("finalize", END)
    return builder.compile(checkpointer=checkpointer)


def guarded(name: str, node: Node) -> Node:
    """Turn any failure inside a node into an AgentNodeError with a safe message."""

    async def run(state: AgentState) -> AgentState:
        try:
            return await node(state)
        except GraphBubbleUp:
            raise  # interrupt() works by raising this; it is control flow, not a failure
        except Exception as error:
            # Only the ticket id and error class: messages and tracebacks can carry
            # ticket text (e.g. Pydantic validation errors echo their input).
            logger.warning(
                "Agent node %s failed for ticket %s: %s",
                name,
                state["ticket"]["ticket_id"],
                type(error).__name__,
            )
            raise AgentNodeError(name, safe_error_message(error), failure_reason(error)) from error

    return run


def failure_reason(error: Exception) -> FailureReason | None:
    """The machine-readable reason, decided by the exception's type, never its text."""
    if isinstance(error, DailyBudgetReached):
        return "llm_budget"
    return None


def safe_error_message(error: Exception) -> str:
    """A short message without provider or database details (those can leak data)."""
    if isinstance(error, LLMError | DailyBudgetError):
        return str(error)  # their messages are written to be safe
    if isinstance(error, EmbeddingError):
        return "the embedding service failed"
    if isinstance(error, psycopg.Error):
        return f"database error ({type(error).__name__})"
    return f"unexpected error ({type(error).__name__})"


class TicketAgent:
    """Start the agent on a ticket, and resume it with a staff decision."""

    def __init__(self, deps: AgentDeps, checkpointer: BaseCheckpointSaver[str] | None = None):
        # Without a checkpointer (evals, unit tests) paused runs live in memory only.
        self.checkpointer = checkpointer or InMemorySaver()
        self.graph = build_agent_graph(deps, self.checkpointer)

    async def start(self, ticket: TicketInput) -> AgentOutcome:
        """Run from the start until the graph finishes or pauses for approval."""
        thread_id = ticket["ticket_id"]
        # A retry of a failed ticket starts clean instead of continuing the failed run.
        await self.checkpointer.adelete_thread(thread_id)
        config = thread_config(thread_id)
        await self.graph.ainvoke(initial_state(ticket), config)
        return await self.outcome(thread_id)

    async def resume(
        self,
        ticket_id: str,
        decision: HumanDecision,
        decided_by: str,
        decided_at: datetime | None = None,
    ) -> AgentOutcome:
        """Continue a paused run with a person's decision and finish it. `decided_by` is
        who decided (the operator's name the dashboard sends)."""
        config = thread_config(ticket_id)
        snapshot = await self.graph.aget_state(config)
        if "human_approval" not in snapshot.next:
            raise NotAwaitingApproval(f"ticket {ticket_id} is not waiting for approval")
        payload = ResumePayload(
            decision=decision, decided_by=decided_by, decided_at=decided_at or datetime.now(UTC)
        )
        await self.graph.ainvoke(Command(resume=payload.model_dump(mode="json")), config)
        return await self.outcome(ticket_id)

    async def finish(self, ticket_id: str) -> AgentOutcome:
        """The outcome of a run, first completing it if a staff decision was recorded but
        the run stopped before `finalize` (a crash between the two checkpoints). The
        recorded decision is applied; nothing new is decided here."""
        config = thread_config(ticket_id)
        snapshot = await self.graph.aget_state(config)
        state = cast(AgentState, snapshot.values)
        if state.get("final_status") is None and state.get("human_decision") and snapshot.next:
            logger.warning("Ticket %s: completing a run with a recorded decision", ticket_id)
            await self.graph.ainvoke(None, config)
        return await self.outcome(ticket_id)

    async def outcome(self, ticket_id: str) -> AgentOutcome:
        snapshot = await self.graph.aget_state(thread_config(ticket_id))
        state = cast(AgentState, snapshot.values)  # the graph's own state schema
        if "human_approval" in snapshot.next:
            return AgentOutcome(status="awaiting_approval", state=state)
        final_status = state.get("final_status")
        if final_status is None:
            raise RuntimeError(f"agent run for ticket {ticket_id} stopped before finishing")
        return AgentOutcome(status=final_status, state=state)


def thread_config(ticket_id: str) -> RunnableConfig:
    return {"configurable": {"thread_id": ticket_id}}
