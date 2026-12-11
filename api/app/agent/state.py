"""The agent's state: one dict that flows through the graph and is checkpointed after
every node.

Nodes return only the keys they change; LangGraph merges them in. Values are plain
JSON (strings, numbers, lists, dicts) so the Postgres checkpointer can store them.
"""

from typing import TypedDict

from app.agent.schemas import (
    ApprovalReason,
    Category,
    FinalStatus,
    HumanDecisionRecord,
    OrderLookup,
    PolicyHitRecord,
    TicketInput,
    ToolCallRecord,
)


class AgentState(TypedDict, total=False):
    ticket: TicketInput
    # classify
    category: Category
    confidence: float
    intent: str
    order_number: str | None
    injection_signals: list[str]
    # lookup_order
    order_lookup: OrderLookup
    order: dict[str, object] | None  # Order.model_dump(mode="json")
    order_email_mismatch: bool
    # search_policies
    policy_hits: list[PolicyHitRecord]
    # draft_reply
    draft_reply: str
    citations: list[PolicyHitRecord]  # the retrieved chunks the draft cites
    invalid_citations: list[str]  # cited IDs that were not retrieved (dropped)
    decision_summary: str
    # compose_reply: the code-composed reply, the only kind that can be sent without a person
    composed_reply: str | None
    composed_citations: list[PolicyHitRecord]
    # every node that calls a tool appends here
    tool_calls: list[ToolCallRecord]
    # policy_gate
    approval_required: bool
    approval_reasons: list[ApprovalReason]
    # human_approval
    human_decision: HumanDecisionRecord | None
    # finalize
    final_status: FinalStatus
    final_reply: str | None


def initial_state(ticket: TicketInput) -> AgentState:
    """A complete starting state, so a re-run never sees values from an earlier run."""
    return AgentState(
        ticket=ticket,
        order_number=None,
        injection_signals=[],
        order_lookup="not_needed",
        order=None,
        order_email_mismatch=False,
        policy_hits=[],
        citations=[],
        invalid_citations=[],
        composed_reply=None,
        composed_citations=[],
        tool_calls=[],
        approval_required=True,
        approval_reasons=[],
        human_decision=None,
        final_reply=None,
    )
