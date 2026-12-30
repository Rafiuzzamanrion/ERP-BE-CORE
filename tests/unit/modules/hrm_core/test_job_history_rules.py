from dataclasses import dataclass
from datetime import date, timedelta
from itertools import pairwise

import pytest

from app.modules.hrm_core.constants import JobReason
from app.modules.hrm_core.services import job_history_rules as rules

HIRED, TODAY = date(2026, 1, 1), date(2026, 6, 15)


@dataclass
class Row:
    effective_from: date
    effective_to: date | None = None
    reason: JobReason = JobReason.CHANGE


def history(*starts: date) -> list[Row]:
    ends = [start - timedelta(days=1) for start in starts[1:]]
    return [Row(s, e) for s, e in zip(starts, [*ends, None], strict=True)]


def apply(rows: list[Row], start: date) -> list[Row]:
    """What the service does with the answer."""
    place = rules.place(rows, start)
    if place.replaces:
        return rows
    place.closes.effective_to = start - timedelta(days=1)
    return sorted([*rows, Row(start, place.end)], key=lambda r: r.effective_from)


def assert_whole(rows: list[Row]) -> None:
    """No gap, no overlap, and only the last row is open."""
    for before, after in pairwise(rows):
        assert before.effective_to == after.effective_from - timedelta(days=1)
    assert [r for r in rows if r.effective_to is None] == [rows[-1]]


def test_a_new_row_closes_the_one_before_it():
    rows = apply(history(HIRED), date(2026, 3, 1))
    assert rows[0].effective_to == date(2026, 2, 28)
    assert_whole(rows)


def test_a_future_row_leaves_today_as_it_is():
    rows = apply(history(HIRED), date(2026, 7, 1))
    assert rules.row_on(rows, TODAY) is rows[0]
    assert rules.row_on(rows, date(2026, 7, 1)) is rows[1]
    assert_whole(rows)


def test_a_back_dated_correction_keeps_the_rows_after_it():
    rows = history(HIRED, date(2026, 5, 1), date(2026, 8, 1))
    rows = apply(rows, date(2026, 3, 1))
    assert [r.effective_from.month for r in rows] == [1, 3, 5, 8]
    assert_whole(rows)


def test_a_correction_on_the_day_a_row_starts_replaces_it():
    rows = history(HIRED, date(2026, 5, 1))
    assert rules.place(rows, HIRED).replaces is rows[0]
    assert rules.place(rows, date(2026, 5, 1)).replaces is rows[1]


def test_nothing_can_start_before_the_joining_date():
    with pytest.raises(rules.BeforeJoining):
        rules.place(history(HIRED), date(2025, 12, 31))


def test_somebody_who_has_not_joined_yet_shows_their_first_row():
    rows = history(date(2026, 9, 1), date(2026, 12, 1))
    assert rules.row_on(rows, TODAY) is None
    assert rules.shown_on(rows, TODAY) is rows[0]
    assert rules.shown_on(rows, date(2026, 12, 5)) is rows[1]


@pytest.mark.parametrize(
    ("start", "reason"),
    [
        (TODAY, JobReason.CORRECTION),
        (date(2026, 2, 1), JobReason.CORRECTION),
        (date(2026, 6, 16), JobReason.CHANGE),
    ],
)
def test_only_a_later_day_is_a_planned_change(start, reason):
    assert rules.reason_for(start, TODAY) is reason


def test_cancelling_a_planned_row_gives_its_time_back():
    rows = history(HIRED, date(2026, 7, 1), date(2026, 9, 1))
    assert rules.before_cancelled(rows, rows[1], TODAY) is rows[0]


def test_only_a_planned_row_can_be_cancelled():
    rows = history(HIRED, date(2026, 5, 1), date(2026, 7, 1))
    for row in rows[:2]:
        with pytest.raises(rules.NotPlanned):
            rules.before_cancelled(rows, row, TODAY)
    # Joining in the future is not a planned change: the first row has to stay.
    rows = history(date(2026, 9, 1))
    with pytest.raises(rules.NotPlanned):
        rules.before_cancelled(rows, rows[0], TODAY)


def test_the_joining_date_moves_within_the_first_row():
    rows = history(HIRED, date(2026, 5, 1))
    assert rules.can_join_on(rows, date(2025, 1, 1))
    assert rules.can_join_on(rows, date(2026, 4, 30))
    assert not rules.can_join_on(rows, date(2026, 5, 1))
    assert rules.can_join_on(history(HIRED), date(2030, 1, 1))
