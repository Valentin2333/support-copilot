"""Report weeks: Monday 00:00 UTC up to (not including) the next Monday 00:00 UTC."""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

WEEK = timedelta(days=7)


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

    def days(self) -> list[date]:
        return [self.start + timedelta(days=n) for n in range(7)]


def week_start_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def week_containing(moment: datetime) -> WeekWindow:
    return WeekWindow(week_start_of(moment.astimezone(UTC).date()))


def last_complete_week(now: datetime) -> WeekWindow:
    return week_containing(now).previous
