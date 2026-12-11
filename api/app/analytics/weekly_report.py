"""Generate a weekly report from the command line and store it in `weekly_reports`.

    uv run python -m app.analytics.weekly_report [--week YYYY-MM-DD] [--out PATH]

`--week` is any day of the week to report (it is moved back to its Monday, UTC); the
default is the last complete week. Running it again replaces that week's report.
`--out` also writes the markdown to a file. Needs the database with migrations applied.
"""

import argparse
import asyncio
import logging
import sys
from datetime import UTC, date, datetime
from pathlib import Path

import psycopg

from app.analytics.service import generate_weekly_report
from app.analytics.weeks import WeekWindow, last_complete_week, week_start_of
from app.config import get_settings

CONNECT_TIMEOUT_S = 10


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate and store a weekly report.")
    parser.add_argument(
        "--week",
        type=date.fromisoformat,
        help="a day of the week to report, YYYY-MM-DD (default: the last complete week)",
    )
    parser.add_argument("--out", type=Path, help="also write the markdown to this file")
    return parser.parse_args(argv)


def chosen_week(week: date | None, now: datetime) -> WeekWindow:
    return last_complete_week(now) if week is None else WeekWindow(week_start_of(week))


async def generate(database_url: str, window: WeekWindow, now: datetime) -> str:
    async with await psycopg.AsyncConnection.connect(
        database_url, connect_timeout=CONNECT_TIMEOUT_S
    ) as conn:
        _, markdown = await generate_weekly_report(conn, window, now)
        await conn.commit()
    return markdown


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    args = parse_args(argv)
    now = datetime.now(UTC)
    window = chosen_week(args.week, now)
    loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    try:
        markdown = asyncio.run(
            generate(get_settings().database_url, window, now), loop_factory=loop_factory
        )
    except psycopg.Error as error:
        print(f"Weekly report failed: database error ({type(error).__name__})")
        return 2
    state = "final" if now >= window.until else "partial, the week is not over"
    print(f"Wrote the weekly report for the week of {window.start} ({state}) to weekly_reports.")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(markdown, encoding="utf-8")
        print(f"Markdown: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
