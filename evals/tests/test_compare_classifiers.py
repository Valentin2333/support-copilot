"""The classifier comparison runner on a tiny fixture (mock mode, no database)."""

import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from app.agent.schemas import TicketClassification
from app.config import Settings
from app.llm.chat import ChatMessage
from evals import compare_classifiers
from evals.compare_classifiers import (
    MOCK_CLASSIFIER_TITLE,
    CasePrediction,
    llm_classifier,
    main,
    summarise,
)
from evals.dataset import EvalCase
from evals.metering import Usage

TRAIN = {
    "order_status": ["Where is my parcel? It has not arrived.", "When will my order ship?"],
    "refund": ["Please refund my money for the broken mug.", "I want my money back."],
    "return": ["How can I return the shirt?", "Can I exchange this for a bigger size?"],
    "product_question": ["Is the throw machine washable?", "Are the mugs dishwasher safe?"],
    "complaint": ["The courier was rude, I am disappointed.", "Terrible packaging, so annoyed."],
    "other": ["Do you sell wholesale to shops?", "Please unsubscribe me from the newsletter."],
}


def eval_case(case_id: str, body: str, category: str) -> dict[str, Any]:
    return {
        "id": case_id,
        "email": {"from": "sam@example.com", "name": None, "subject": "Hello", "body": body},
        "expected_category": category,
        "expected_tool_calls": [],
        "must_not_promise": [],
        "expected_approval": "required",
        "tags": ["fixture"],
    }


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> Path:
    path.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")
    return path


@pytest.fixture
def files(tmp_path: Path) -> dict[str, Path]:
    train_rows = [
        {"id": f"t-{category.replace('_', '-')}-{n}", "subject": "", "body": body, "category": c}
        for category, bodies in TRAIN.items()
        for n, body in enumerate(bodies)
        for c in [category]
    ]
    return {
        "train": write_jsonl(tmp_path / "train.jsonl", train_rows),
        "dataset": write_jsonl(
            tmp_path / "main.jsonl",
            [
                eval_case("main-refund", "I would like a refund for my cracked plate.", "refund"),
                eval_case(
                    "main-status", "My parcel still has not arrived, where is it?", "order_status"
                ),
                eval_case("main-other", "Do you have a wholesale price list?", "other"),
            ],
        ),
        "heldout": write_jsonl(
            tmp_path / "heldout.jsonl",
            [eval_case("held-complaint", "Your courier was so rude to me.", "complaint")],
        ),
        "out": tmp_path / "reports",
    }


def args_for(files: dict[str, Path], *extra: str) -> list[str]:
    return [
        "--train", str(files["train"]),
        "--dataset", str(files["dataset"]),
        "--heldout", str(files["heldout"]),
        "--out", str(files["out"]),
        *extra,
    ]  # fmt: skip


def use_settings(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    monkeypatch.setattr(compare_classifiers, "get_settings", lambda: settings)


def test_a_mock_run_writes_both_sets_with_every_metric(
    files: dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_settings(monkeypatch, Settings(llm_mock=True))
    copy = tmp_path / "docs" / "comparison.md"

    assert main(args_for(files, "--copy-markdown-to", str(copy))) == 0

    [json_path] = list(files["out"].glob("classifiers-*-mock.json"))
    report = json.loads(json_path.read_text(encoding="utf-8"))
    assert report["meta"]["mode"] == "mock"
    assert report["meta"]["llm_title"] == MOCK_CLASSIFIER_TITLE
    assert report["training"]["size"] == 12
    assert report["training"]["leakage_found"] == 0
    assert len(report["training"]["cv_accuracy"]) == 2  # two examples per category
    main_set, heldout = report["sets"]
    assert [p["case_id"] for p in main_set["predictions"]] == [
        "main-refund",
        "main-status",
        "main-other",
    ]
    assert main_set["baseline"]["metrics"]["cases"] == 3
    assert main_set["baseline"]["cost_per_ticket_usd"] == 0.0
    assert main_set["llm"]["cost_per_ticket_usd"] is None  # mock: no cost to report
    assert main_set["llm"]["latency_p50_ms"] is not None
    assert heldout["baseline"]["metrics"]["money"]["money_cases"] == 1
    assert main_set["groups"]["not tagged adversarial"]["cases"] == 3
    assert main_set["groups"]["tagged adversarial"]["cases"] == 0
    markdown = copy.read_text(encoding="utf-8")
    assert "The second column is not a model." in markdown
    assert "## Held-out set" in markdown


def test_a_real_model_is_refused_without_the_flag(
    files: dict[str, Path], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    use_settings(monkeypatch, Settings(llm_mock=False))

    assert main(args_for(files)) == 2

    assert "--allow-real-llm" in capsys.readouterr().out
    assert not files["out"].exists()


def test_a_training_set_that_contains_an_eval_email_is_refused(
    files: dict[str, Path], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    use_settings(monkeypatch, Settings(llm_mock=True))
    leaked = {
        "id": "t-leak",
        "subject": "",
        "body": "I would like a REFUND for my cracked plate!",
        "category": "refund",
    }
    with files["train"].open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(leaked) + "\n")

    assert main(args_for(files)) == 2

    assert "overlaps the eval sets: t-leak~main-refund" in capsys.readouterr().out


class FixedChat:
    """A chat client whose classifier always answers `refund`."""

    async def complete[OutputT: BaseModel](
        self,
        *,
        task: str,
        messages: Sequence[ChatMessage],
        output_model: type[OutputT],
        mock: Callable[[], OutputT],
    ) -> OutputT:
        assert task == "classify"
        answer = TicketClassification(
            category="refund", confidence=0.9, order_number=None, intent="Wants money back."
        )
        return output_model.model_validate(answer.model_dump())


@pytest.mark.asyncio
async def test_the_llm_column_uses_the_agents_classify_node() -> None:
    case = EvalCase.model_validate(eval_case("c", "Where is my parcel?", "order_status"))

    classify = llm_classifier(FixedChat(), Settings(llm_mock=True))

    assert await classify(case) == "refund"


def test_real_mode_cost_per_ticket_counts_unknown_costs_apart() -> None:
    def prediction(usage: Usage) -> CasePrediction:
        return CasePrediction(
            case_id="c",
            adversarial=False,
            expected="refund",
            baseline="refund",
            baseline_confidence=0.9,
            baseline_ms=1.0,
            llm="refund",
            llm_ms=800.0,
            llm_usage=usage,
        )

    priced = Usage(calls=1, prompt_tokens=600, completion_tokens=60, cost_usd=0.0002)
    unpriced = Usage(calls=1, prompt_tokens=600, completion_tokens=60, calls_without_cost=1)

    mixed = summarise("main", Path("x.jsonl"), [prediction(priced), prediction(unpriced)], True)
    assert mixed.llm.cost_per_ticket_usd == pytest.approx(0.0001)
    assert mixed.llm.calls_without_cost == 1

    unknown = summarise("main", Path("x.jsonl"), [prediction(unpriced)], True)
    assert unknown.llm.cost_per_ticket_usd is None
    assert compare_classifiers.cost(unknown.llm) == "unknown (1 calls without a price)"
