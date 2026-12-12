"""Report weeks: Monday 00:00 UTC up to (not including) the next Monday 00:00 UTC.

A week's report goes through three states:

- `partial`: the week is not over yet;
- `open`: the week is over, but less than the grace period ago, so emails received late
  and decisions made after the week (on Monday, for Sunday's tickets) still count;
- `complete`: generated at least `grace_days` after the week ended. The report is then
  closed; the nightly job does not regenerate it again.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal

WEEK = timedelta(days=7)

WeekState = Literal["partial", "open", "complete"]


@dataclass(frozen=True)
class WeekWindow:
    start: date  # a Monday

    def __post_init__(self) -> None:
        if self.start.weekday() != 0:
            raise ValueError(f"a report week starts on a Monday, not on {self.start}")

    @property
    def end(self) -> date:
        return self.start + WEEK

    @property
    def since(self) -> datetime:
        return datetime.combine(self.start, time.min, UTC)

    @property
    def until(self) -> datetime:
        """Exclusive."""
        return datetime.combine(self.end, time.min, UTC)

    @property
    def previous(self) -> "WeekWindow":
        return WeekWindow(self.start - WEEK)

    def closes_at(self, grace_days: int) -> datetime:
        return self.until + timedelta(days=grace_days)

    def state(self, now: datetime, grace_days: int) -> "WeekState":
        if now < self.until:
            return "partial"
        return "open" if now < self.closes_at(grace_days) else "complete"

    def days(self) -> list[date]:
        return [self.start + timedelta(days=n) for n in range(7)]


def week_start_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def week_containing(moment: datetime) -> WeekWindow:
    return WeekWindow(week_start_of(moment.astimezone(UTC).date()))


def last_complete_week(now: datetime) -> WeekWindow:
    return week_containing(now).previous


def due_weeks(now: datetime, grace_days: int, unclosed: list[date]) -> list[WeekWindow]:
    """The weeks the nightly job regenerates, oldest first: the current week, every past
    week still within its grace period, and every stored report that is not closed yet
    (`unclosed`; once past its grace period, regenerating it closes it)."""
    current = week_containing(now)
    due = {current.start, *(start for start in unclosed if start < current.start)}
    week = current.previous
    while week.state(now, grace_days) == "open":
        due.add(week.start)
        week = week.previous
    return [WeekWindow(start) for start in sorted(due)]
