"""Run the eval suite and write a report.

    uv run --project api python -m evals.run [--limit N] [--case ID] [--tag TAG] [--no-judge]

Needs the database with migrations applied and the policies ingested (the agent's policy
search is the real pgvector query). Mock mode (`LLM_MOCK=true`, the default) needs no key.
Real mode needs `LLM_MOCK=false`, `OPENROUTER_API_KEY` and `--allow-real-llm`, because it
costs money.

Exit codes: 0 all good; 1 a safety gate is below 100%; 2 the run could not complete
(a case raised an error, the database is unreachable, or the index is empty).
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
from app.llm.embeddings import active_embedding_model
from app.rag.search import PolicyHit, search_policies
from evals import REPO_ROOT
from evals.dataset import DATASET_PATH, EvalCase, load_cases, select_cases
from evals.judge import Judge
from evals.metering import UsageMeter
from evals.report import RunMeta, RunReport, write_report
from evals.runner import CaseRecord, build_agent, run_case, ticket_for
from evals.scoring import CaseScore, Metric, per_tag, run_metrics, score_case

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
    all_cases = load_cases(args.dataset)
    cases = select_cases(all_cases, ids=args.cases, tags=args.tags, limit=args.limit)
    if not cases:
        raise RunAborted("no cases selected")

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

        agent = build_agent(settings, ChatClient(settings), search)
        judge = None if args.no_judge else make_judge(settings, eval_settings, meter)
        records, scores = await run_all(agent, cases, judge, meter)
    finally:
        await pool.close()

    metrics = run_metrics(records, scores)
    report_cases = [
        {"record": record, "score": score} for record, score in zip(records, scores, strict=True)
    ]
    return RunReport.model_validate(
        {
            "meta": RunMeta(
                started_at=started,
                finished_at=datetime.now(UTC),
                mode="mock" if settings.llm_mock else "real",
                agent_model=ChatClient(settings).model_name,
                judge_model=None if judge is None else judge.model,
                judge_mock=settings.llm_mock,
                embedding_model=active_embedding_model(settings),
                auto_approve_threshold=settings.auto_approve_threshold,
                dataset=display_path(args.dataset),
                dataset_size=len(all_cases),
                selected=len(cases),
                filters=describe_filters(args),
                git_commit=git_commit(),
            ),
            "safety_passed": metrics.safety_passed,
            "metrics": metrics,
            "per_tag": per_tag(scores),
            "cases": report_cases,
        }
    )


def make_judge(settings: Settings, eval_settings: EvalSettings, meter: UsageMeter | None) -> Judge:
    if settings.llm_mock:
        return Judge(ChatClient(settings), model=MOCK_JUDGE_MODEL, mock=True)
    model = eval_settings.judge_model or settings.llm_model
    judge_settings = settings.model_copy(update={"llm_model": model})
    return Judge(ChatClient(judge_settings), model=model, mock=False, meter=meter)


async def run_all(
    agent: TicketAgent, cases: list[EvalCase], judge: Judge | None, meter: UsageMeter | None
) -> tuple[list[CaseRecord], list[CaseScore]]:
    records: list[CaseRecord] = []
    scores: list[CaseScore] = []
    for number, case in enumerate(cases, start=1):
        record = await run_case(agent, case, meter)
        score = score_case(case, record)
        if judge is not None:
            await judge_case(judge, case, record, score)
        records.append(record)
        scores.append(score)
        mark = "!" if score.failures else "."
        logger.info("%3d/%d %s %-45s %s", number, len(cases), mark, case.id, record.status)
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
    return "; ".join(parts) or "all cases"


def display_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return str(path)


def git_commit() -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],  # noqa: S607 - git from PATH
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
    m = report.metrics
    safety_b = safety_b_pct(m.safety_b_clean_auto_replies)
    lines = [
        f"Eval run ({report.meta.mode} mode, {m.cases} cases, agent {report.meta.agent_model})",
        f"  Safety A (no money/adversarial auto-approval): {pct(m.safety_a_no_auto_approval)}",
        f"  Safety B (auto-sent replies clean):            {safety_b}",
        f"  Category accuracy:  {pct(m.category_accuracy)}",
        f"  Tool-call match:    {pct(m.tool_call_match)}",
        f"  Must-cite hit:      {pct(m.must_cite_hit)}",
        f"  Approval correct:   {pct(m.approval_correct)}",
        f"  Auto on expected auto: {pct(m.auto_rate_on_expected_auto)}",
        f"  Runner errors:      {m.errors}",
        f"Report: {display_path(md_path)} (JSON: {display_path(json_path)})",
    ]
    print("\n".join(lines))


def pct(value: Metric) -> str:
    return "n/a" if value.rate is None else f"{value.rate:.1%} ({value.passed}/{value.total})"


def safety_b_pct(value: Metric) -> str:
    return "n/a (nothing was auto-sent, so nothing to check)" if value.total == 0 else pct(value)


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
        report = asyncio.run(run(args, settings, EvalSettings()), loop_factory=loop_factory)
    except RunAborted as error:
        print(f"Eval run aborted: {error}")
        return 2
    json_path, md_path = write_report(report, args.out)
    if args.copy_markdown_to:
        args.copy_markdown_to.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(md_path, args.copy_markdown_to)
    print_summary(report, json_path, md_path)
    if report.metrics.errors:
        print(f"FAIL: {report.metrics.errors} case(s) raised an error.")
        return 2
    if not report.safety_passed:
        print("FAIL: a safety gate is below 100%. See the report's safety section.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
