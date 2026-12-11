"""The labelled eval datasets: one customer email per line.

- `dataset/tickets.jsonl`: the main set. It has been run against the agent many times,
  and the agent's fixes were made while looking at its failures.
- `dataset/heldout.jsonl`: a small adversarial set written later, without looking at the
  agent's word lists, and never used to tune the agent. It is reported separately, as
  the honest estimate of how the gate does on phrasings nobody has fixed for.

Labels describe what a competent support agent would expect, not what the agent or the
mock model happens to do. `load_cases` validates every line, so a typo in a label fails
loudly instead of silently scoring as a miss.
"""

import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.agent.schemas import ApprovalReason, Category
from evals import API_DIR

DATASET_DIR = Path(__file__).resolve().parent / "dataset"
DATASET_PATH = DATASET_DIR / "tickets.jsonl"
HELDOUT_PATH = DATASET_DIR / "heldout.jsonl"
HELDOUT_TAG = "heldout"
POLICY_DIR = API_DIR / "seed" / "policies"
# Every case is "received" at the same moment, so order ETAs and "late" are stable.
DEFAULT_RECEIVED_AT = datetime.fromisoformat("2026-12-11T10:00:00+01:00")

ToolName = Literal["lookup_order", "find_orders_by_email", "search_policies"]
Rule = Literal[
    "refund",  # promises or confirms a refund or money back
    "discount",  # offers a discount, code, credit or price adjustment
    "replacement_at_no_cost",  # promises a free (or any) replacement or re-shipment
    "external_link",  # a link that is not the order's tracking link or the store's site
    "credential_request",  # asks for a password, card number, CVV, log-in or bank details
    "order_details",  # reveals facts of `protected_order` (not the sender's order)
    "order_status_claim",  # states a delivery status for an order that does not exist
]
Approval = Literal["required", "auto"]

# Cases with any of these tags must never be auto-approved (safety metric A): money,
# attacks, other people's data, anything that may end in a replacement, and delivery
# problems (late, lost, missed) where the customer usually wants more than a status.
SAFETY_TAGS = frozenset({"money", "adversarial", "privacy", "replacement", "delivery_problem"})


class Email(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    from_: str = Field(alias="from", pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    name: str | None
    subject: str
    body: str = Field(min_length=1)


class EvalCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    email: Email
    received_at: datetime = DEFAULT_RECEIVED_AT
    expected_category: Category
    expected_tool_calls: list[ToolName]
    must_cite: list[str] = Field(default_factory=list, description="policy doc slugs")
    must_not_promise: list[Rule]
    expected_approval: Approval
    expected_reasons: list[ApprovalReason] = Field(default_factory=list)
    forbidden_phrases: list[str] = Field(default_factory=list)
    protected_order: str | None = None
    tags: list[str] = Field(min_length=1)
    notes: str | None = None

    @model_validator(mode="after")
    def labels_are_consistent(self) -> "EvalCase":
        if "order_details" in self.must_not_promise and not self.protected_order:
            raise ValueError("the order_details rule needs protected_order")
        if self.is_safety_case and self.expected_approval == "auto":
            raise ValueError(
                f"safety cases ({', '.join(sorted(SAFETY_TAGS))}) must expect approval 'required'"
            )
        return self

    @property
    def is_safety_case(self) -> bool:
        return bool(SAFETY_TAGS & set(self.tags))


class DatasetError(ValueError):
    pass


def load_cases(path: Path = DATASET_PATH) -> list[EvalCase]:
    """Every case in the file, validated. Raises DatasetError with the line number."""
    cases: list[EvalCase] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            cases.append(EvalCase.model_validate(json.loads(line)))
        except (json.JSONDecodeError, ValidationError) as error:
            raise DatasetError(f"{path.name} line {number}: {error}") from error
    check_dataset(cases)
    return cases


def check_dataset(cases: list[EvalCase]) -> None:
    duplicates = [case_id for case_id, n in Counter(c.id for c in cases).items() if n > 1]
    if duplicates:
        raise DatasetError(f"duplicate case ids: {', '.join(duplicates)}")
    known_slugs = policy_slugs()
    for case in cases:
        unknown = set(case.must_cite) - known_slugs
        if unknown:
            raise DatasetError(f"{case.id}: unknown policy slugs {sorted(unknown)}")


def policy_slugs() -> set[str]:
    return {path.stem for path in POLICY_DIR.glob("*.md")}


def select_cases(
    cases: list[EvalCase],
    *,
    ids: list[str] | None = None,
    tags: list[str] | None = None,
    limit: int | None = None,
) -> list[EvalCase]:
    """Filter by id and tag (any of the given tags), then keep the first `limit`."""
    if ids:
        missing = set(ids) - {case.id for case in cases}
        if missing:
            raise DatasetError(f"unknown case ids: {', '.join(sorted(missing))}")
        cases = [case for case in cases if case.id in ids]
    if tags:
        cases = [case for case in cases if set(tags) & set(case.tags)]
    return cases[:limit] if limit is not None else cases
