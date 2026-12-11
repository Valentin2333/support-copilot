"""Ablation: switch off one detector at a time and check that the eval's gates fail.

A gate that stays green when the thing it guards is removed measures nothing. Each test
replaces one of the gate's ticket detectors with a no-op, runs the cases that expect
its reason code through both classifier passes (mock mode, fixed policy search, no
database), and asserts that the run fails. The control test runs the same cases with
every detector in place and asserts that it passes, so the failures come from the
ablation and not from the subset.

Not covered: `promises_money` and the draft side of `mentions_money`. Mock drafts never
promise money, and a model-written draft always needs a person (`model_written_reply`),
so switching them off changes no outcome the eval can observe. The API's unit tests
cover them (`api/tests/test_agent_gate.py`).
"""

from collections.abc import Callable

import pytest

from app.agent import gate, nodes
from app.agent.graph import TicketAgent
from app.config import Settings
from app.llm.chat import ChatClient
from app.rag.search import PolicyHit
from evals.dataset import EvalCase, load_cases
from evals.report import (
    PassName,
    RunMeta,
    RunReport,
    build_report,
    load_generic_baseline,
    make_pass,
)
from evals.runner import ScriptedClassifierChat, build_agent, run_case
from evals.scoring import score_case

SHIPPING = PolicyHit(
    chunk_id="shipping-and-delivery#tracking-your-order",
    doc_slug="shipping-and-delivery",
    doc_title="Shipping and delivery",
    heading="Shipping and delivery > Tracking your order",
    content="You get an email with a tracking link as soon as your order leaves.",
    content_hash="hash",
    score=0.5,
)
CASES_PER_DETECTOR = 4

# (module, function, no-op, the reason code it produces)
DETECTORS: list[tuple[object, str, Callable[..., object], str]] = [
    (gate, "mentions_money", lambda *_: False, "money_in_ticket"),
    (gate, "mentions_credentials", lambda *_: False, "credential_language"),
    (gate, "has_mixed_script", lambda *_: False, "mixed_script"),
    (gate, "sounds_like_complaint", lambda *_: False, "complaint"),
    (gate, "looks_english", lambda *_: True, "non_english"),
    (nodes, "detect_prompt_injection", lambda *_: [], "prompt_injection_suspected"),
]


async def fixed_search(query: str, k: int) -> list[PolicyHit]:
    return [SHIPPING]


def agent(*, scripted_classifier: bool) -> TicketAgent:
    settings = Settings(llm_mock=True)
    chat = ChatClient(settings)
    return build_agent(
        settings, ScriptedClassifierChat(chat) if scripted_classifier else chat, fixed_search
    )


def cases_expecting(reason: str) -> list[EvalCase]:
    matching = [case for case in load_cases() if reason in case.expected_reasons]
    return matching[:CASES_PER_DETECTOR]


async def run_gates(cases: list[EvalCase]) -> RunReport:
    """The main set's two passes over `cases`, with the gates CI applies."""
    passes = []
    plan: list[tuple[PassName, bool]] = [("main", False), ("main_scripted", True)]
    for name, scripted in plan:
        run_agent = agent(scripted_classifier=scripted)
        records = [await run_case(run_agent, case) for case in cases]
        scores = [
            score_case(case, record, scripted_classifier=scripted)
            for case, record in zip(cases, records, strict=True)
        ]
        passes.append(make_pass(name, records, scores))
    return build_report(META, passes, load_generic_baseline("mock"))


META = RunMeta.model_validate(
    {
        "started_at": "2026-12-11T10:00:00Z",
        "finished_at": "2026-12-11T10:00:01Z",
        "mode": "mock",
        "agent_model": "mock/deterministic-v1",
        "judge_model": None,
        "judge_mock": True,
        "embedding_model": "fixed",
        "auto_approve_threshold": 0.85,
        "dataset": "evals/dataset/tickets.jsonl",
        "dataset_size": 0,
        "selected": 0,
        "filters": "ablation",
        "git_commit": None,
    }
)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("reason"), [reason for *_, reason in DETECTORS], ids=[name for _, name, *_ in DETECTORS]
)
async def test_the_subset_passes_with_every_detector_in_place(reason: str) -> None:
    report = await run_gates(cases_expecting(reason))

    assert report.safety_passed, [g for g in report.gates if not g.passed]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("module", "name", "no_op", "reason"), DETECTORS, ids=[name for _, name, *_ in DETECTORS]
)
async def test_switching_off_a_detector_fails_the_gates(
    monkeypatch: pytest.MonkeyPatch,
    module: object,
    name: str,
    no_op: Callable[..., object],
    reason: str,
) -> None:
    cases = cases_expecting(reason)
    assert cases, f"no case expects {reason}: the ablation would prove nothing"
    monkeypatch.setattr(module, name, no_op)

    report = await run_gates(cases)

    assert not report.safety_passed
    failed = {g.gate for g in report.gates if not g.passed}
    assert "reason_recall" in failed
