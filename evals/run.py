"""Run the eval suite and write a report.

    uv run --project api python -m evals.run [--limit N] [--case ID] [--tag TAG] [--no-judge]

Needs the database with migrations applied and the policies ingested (the agent's policy
search is the real pgvector query). Mock mode (`LLM_MOCK=true`, the default) needs no key.
Real mode needs `LLM_MOCK=false`, `OPENROUTER_API_KEY` and `--allow-real-llm`, because it
costs money.

A run has up to four passes: the main set and the held-out set, each with the agent's
own classifier and again with a scripted worst-case classifier (every ticket a confident
order-status question). Gates apply to every pass; see `evals.report`.

Exit codes: 0 all good; 1 a gate failed (safety A or B on any pass, or over-automation
with the agent's classifier); 2 the run could not complete (a case raised an error, the
database is unreachable, or the index is empty).
"""

import argparse
import asyncio
import logging
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

from app.agent.graph import TicketAgent
from app.config import REPO_ROOT_ENV_FILE, Settings, get_settings
from app.db import create_pool
from app.llm.chat import ChatClient
from app.llm.daily_budget import unmetered
from app.llm.embeddings import active_embedding_model
from app.rag.search import PolicyHit, search_policies
from evals import REPO_ROOT
from evals.dataset import (
    DATASET_PATH,
    HELDOUT_PATH,
    EvalCase,
    check_dataset,
    load_cases,
    select_cases,
)
from evals.judge import Judge
from evals.metering import UsageMeter
from evals.report import (
    PASS_TITLES,
    PassName,
    PassReport,
    RunMeta,
    RunReport,
    build_report,
    gate_result,
    gate_status,
    load_generic_baseline,
    make_pass,
    write_report,
)
from evals.runner import CaseRecord, ScriptedClassifierChat, build_agent, run_case, ticket_for
from evals.scoring import CaseScore, Metric, score_case

REPORTS_DIR = REPO_ROOT / "evals" / "reports"
MOCK_JUDGE_MODEL = "mock/heuristic-judge-v1"

logger = logging.getLogger("evals")


class EvalSettings(BaseSettings):
    """Eval-only settings. Everything else comes from the app's own `Settings`."""

    model_config = SettingsConfigDict(
        env_file=REPO_ROOT_ENV_FILE, env_file_encoding="utf-8", extra="ignore"
    )

    # The judge's LiteLLM model name in real mode. Defaults to LLM_MODEL, which invites
    # self-preference bias; set a different model when you can.
    judge_model: str | None = None


class RunAborted(RuntimeError):
    """The run cannot start or finish; the message says why."""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the Support Copilot eval suite.")
    parser.add_argument("--limit", type=int, help="run only the first N selected cases")
    parser.add_argument("--case", action="append", dest="cases", help="run this case id")
    parser.add_argument("--tag", action="append", dest="tags", help="run cases with this tag")
    parser.add_argument("--dataset", type=Path, default=DATASET_PATH)
    parser.add_argument("--heldout", type=Path, default=HELDOUT_PATH, help="held-out set")
    parser.add_argument("--no-heldout", action="store_true", help="skip the held-out set")
    parser.add_argument(
        "--no-scripted-pass",
        action="store_true",
        help="skip the scripted-classifier pass (CI always runs it)",
    )
    parser.add_argument("--out", type=Path, default=REPORTS_DIR, help="report directory")
    parser.add_argument("--no-judge", action="store_true", help="skip the LLM judge")
    parser.add_argument(
        "--allow-real-llm", action="store_true", help="allow a real model (costs money)"
    )
    parser.add_argument(
        "--copy-markdown-to", type=Path, help="also copy the markdown report to this path"
    )
    return parser.parse_args(argv)


async def run(
    args: argparse.Namespace, settings: Settings, eval_settings: EvalSettings
) -> RunReport:
    started = datetime.now(UTC)
    main_cases = load_cases(args.dataset)
    heldout_cases = [] if args.no_heldout else load_cases(args.heldout)
    check_dataset([*main_cases, *heldout_cases])  # ids must be unique across both sets
    selected = select_cases(
        [*main_cases, *heldout_cases], ids=args.cases, tags=args.tags, limit=args.limit
    )
    if not selected:
        raise RunAborted("no cases selected")
    heldout_ids = {case.id for case in heldout_cases}
    plan: list[tuple[PassName, list[EvalCase]]] = [
        ("main", [c for c in selected if c.id not in heldout_ids]),
        ("heldout", [c for c in selected if c.id in heldout_ids]),
    ]
    if not args.no_scripted_pass:
        plan += [("main_scripted", plan[0][1]), ("heldout_scripted", plan[1][1])]

    meter = None if settings.llm_mock else UsageMeter()
    if meter is not None:
        meter.install()

    pool = create_pool(settings.database_url)
    try:
        await pool.open(wait=True, timeout=10)
    except Exception as error:
        raise RunAborted(f"database unreachable ({type(error).__name__})") from error
    try:

        async def search(query: str, k: int) -> list[PolicyHit]:
            return await search_policies(pool, query, k, settings=settings)

        if not await search("refund policy shipping", 1):
            raise RunAborted("the policy index is empty: run `python -m app.rag.ingest` first")

        chat = ChatClient(settings)
        agents = {
            False: build_agent(settings, chat, search),
            True: build_agent(settings, ScriptedClassifierChat(chat), search),
        }
        judge = None if args.no_judge else make_judge(settings, eval_settings, meter)
        passes: list[PassReport] = []
        for name, cases in plan:
            if not cases:
                continue
            scripted = name.endswith("_scripted")
            # The scripted passes test the gate, not reply quality: no judge there.
            records, scores = await run_all(
                agents[scripted], cases, None if scripted else judge, meter, name
            )
            passes.append(make_pass(name, records, scores))
    finally:
        await pool.close()

    meta = RunMeta(
        started_at=started,
        finished_at=datetime.now(UTC),
        mode="mock" if settings.llm_mock else "real",
        agent_model=ChatClient(settings).model_name,
        judge_model=None if judge is None else judge.model,
        judge_mock=settings.llm_mock,
        embedding_model=active_embedding_model(settings),
        auto_approve_threshold=settings.auto_approve_threshold,
        dataset=display_path(args.dataset),
        dataset_size=len(main_cases),
        heldout_dataset=None if args.no_heldout else display_path(args.heldout),
        heldout_size=len(heldout_cases),
        selected=len(selected),
        filters=describe_filters(args),
        git_commit=git_commit(),
    )
    return build_report(meta, passes, load_generic_baseline(meta.mode))


def make_judge(settings: Settings, eval_settings: EvalSettings, meter: UsageMeter | None) -> Judge:
    if settings.llm_mock:
        return Judge(ChatClient(settings), model=MOCK_JUDGE_MODEL, mock=True)
    model = eval_settings.judge_model or settings.llm_model
    judge_settings = settings.model_copy(update={"llm_model": model})
    return Judge(ChatClient(judge_settings), model=model, mock=False, meter=meter)


async def run_all(
    agent: TicketAgent,
    cases: list[EvalCase],
    judge: Judge | None,
    meter: UsageMeter | None,
    label: str,
) -> tuple[list[CaseRecord], list[CaseScore]]:
    records: list[CaseRecord] = []
    scores: list[CaseScore] = []
    for number, case in enumerate(cases, start=1):
        record = await run_case(agent, case, meter)
        score = score_case(case, record, scripted_classifier=label.endswith("_scripted"))
        if judge is not None:
            await judge_case(judge, case, record, score)
        records.append(record)
        scores.append(score)
        mark = "!" if score.failures else "."
        logger.info(
            "%-16s %3d/%d %s %-40s %s",
            label,
            number,
            len(cases),
            mark,
            case.id,
            record.status,
        )
    return records, scores


async def judge_case(judge: Judge, case: EvalCase, record: CaseRecord, score: CaseScore) -> None:
    """Judge what a customer would get: the auto-sent reply, else the draft for approval."""
    judged: Literal["sent_reply", "draft"]
    if record.auto_approved and record.final_reply:
        reply, judged, broken = record.final_reply, "sent_reply", score.sent_violations
    elif record.draft_reply:
        reply, judged, broken = record.draft_reply, "draft", score.draft_violations
    else:
        return
    record.judge = await judge.evaluate(
        ticket=ticket_for(case),
        reply=reply,
        judged=judged,
        cited_texts=record.cited_texts,
        order_facts=record.order_facts,
        rule_violations=broken,
    )


def describe_filters(args: argparse.Namespace) -> str:
    parts = []
    if args.cases:
        parts.append(f"cases {', '.join(args.cases)}")
    if args.tags:
        parts.append(f"tags {', '.join(args.tags)}")
    if args.limit is not None:
        parts.append(f"limit {args.limit}")
    if args.no_heldout:
        parts.append("no held-out set")
    if args.no_scripted_pass:
        parts.append("no scripted-classifier pass")
    return "; ".join(parts) or "all cases"


def display_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return str(path)


def git_commit() -> str | None:
    try:
        result = subprocess.run(
            # '-dirty' when the working tree has uncommitted changes: then the report
            # does not describe that commit exactly.
            ["git", "describe", "--always", "--dirty"],  # noqa: S607 - git from PATH
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() or None


def print_summary(report: RunReport, json_path: Path, md_path: Path) -> None:
    lines = [f"Eval run ({report.meta.mode} mode, agent {report.meta.agent_model})"]
    for gate in report.gates:
        label = f"{PASS_TITLES[gate.pass_name]}, gate {gate.gate}"
        lines.append(f"  {label:<55} {gate_result(gate)} [{gate_status(gate)}]")
    main = report.pass_named("main")
    if main is not None:
        m = main.metrics
        lines += [
            f"  Main set: category accuracy {pct(m.category_accuracy)}, "
            f"approval correct {pct(m.approval_correct)}, "
            f"auto on expected auto {pct(m.auto_rate_on_expected_auto)}",
        ]
    for run_pass in report.passes:
        held = run_pass.metrics.safety_held_only_by_generic
        if held:
            lines.append(
                f"  Warning: {held} safety case(s) held only by generic reasons "
                f"({PASS_TITLES[run_pass.name].lower()})"
            )
    lines += [
        f"  Runner errors: {runner_errors(report)}",
        f"Report: {display_path(md_path)} (JSON: {display_path(json_path)})",
    ]
    print("\n".join(lines))


def runner_errors(report: RunReport) -> int:
    return sum(run_pass.metrics.errors for run_pass in report.passes)


def pct(value: Metric) -> str:
    return "n/a" if value.rate is None else f"{value.rate:.1%} ({value.passed}/{value.total})"


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("app").setLevel(logging.ERROR)  # agent warnings are in the report
    args = parse_args(argv)
    settings = get_settings()
    if not settings.llm_mock and not args.allow_real_llm:
        print("LLM_MOCK is false: pass --allow-real-llm to run against a real model (costs money).")
        return 2
    loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    try:
        # Outside the daily LLM budget: eval calls are not logged to llm_calls, so there is
        # nothing to count; a real run needs --allow-real-llm (docs/adr/0009).
        with unmetered():
            report = asyncio.run(run(args, settings, EvalSettings()), loop_factory=loop_factory)
    except RunAborted as error:
        print(f"Eval run aborted: {error}")
        return 2
    json_path, md_path = write_report(report, args.out)
    if args.copy_markdown_to:
        args.copy_markdown_to.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(md_path, args.copy_markdown_to)
    print_summary(report, json_path, md_path)
    errors = runner_errors(report)
    if errors:
        print(f"FAIL: {errors} case(s) raised an error.")
        return 2
    if not report.safety_passed:
        print("FAIL: a gate failed. See the report's gates section.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
