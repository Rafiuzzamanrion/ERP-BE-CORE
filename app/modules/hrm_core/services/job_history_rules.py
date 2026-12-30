"""How the dated rows of somebody's job fit together.

The rows of one employee have no gaps and no overlaps, and only the last one is open.
Rows are given in the order of their dates.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from app.modules.hrm_core.constants import JobReason


class Row(Protocol):
    effective_from: date
    effective_to: date | None


class BeforeJoining(ValueError):
    """Nothing can start before the first row."""


class NotPlanned(ValueError):
    """The row has started, or it is the first one."""


@dataclass(frozen=True)
class Place[R: Row]:
    """Where a new row goes. Either it replaces a row, or it cuts one short."""

    replaces: R | None = None
    closes: R | None = None
    end: date | None = None


def row_on[R: Row](rows: Sequence[R], day: date) -> R | None:
    for row in rows:
        if row.effective_from <= day and (
            row.effective_to is None or row.effective_to >= day
        ):
            return row
    return None


def shown_on[R: Row](rows: Sequence[R], day: date) -> R:
    """The job on that day. Before somebody joins: the one they will start with."""
    return row_on(rows, day) or rows[0]


def place[R: Row](rows: Sequence[R], start: date) -> Place[R]:
    current = row_on(rows, start)
    if current is None:
        raise BeforeJoining
    if current.effective_from == start:
        return Place(replaces=current)
    return Place(closes=current, end=current.effective_to)


def reason_for(start: date, today: date) -> JobReason:
    return JobReason.CHANGE if start > today else JobReason.CORRECTION


def before_cancelled[R: Row](rows: Sequence[R], row: R, today: date) -> R:
    """The row that gets the time of a cancelled one."""
    position = rows.index(row)
    if position == 0 or row.effective_from <= today:
        raise NotPlanned
    return rows[position - 1]


def can_join_on(rows: Sequence[Row], day: date) -> bool:
    end = rows[0].effective_to
    return end is None or day <= end
