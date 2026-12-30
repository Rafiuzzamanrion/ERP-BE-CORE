from datetime import date

import pytest

from app.modules.hrm_core.services.reporting_rules import (
    Line,
    leads_to,
    makes_a_loop,
    team_of,
)

JAN, MAR, JUL = date(2026, 1, 1), date(2026, 3, 1), date(2026, 7, 1)


def test_a_team_is_everybody_below_and_the_leader():
    managers = {
        "boss": None,
        "lead": "boss",
        "dev": "lead",
        "tester": "lead",
        "hr": "boss",
    }
    assert team_of("lead", managers) == {"lead", "dev", "tester"}
    assert team_of("boss", managers) == set(managers)
    assert team_of("dev", managers) == {"dev"}


def test_a_team_ends_even_if_the_data_goes_round():
    assert team_of("a", {"a": "c", "b": "a", "c": "b"}) == {"a", "b", "c"}


def test_leads_to():
    parents = {"c": "b", "b": "a", "a": None}
    assert leads_to("c", "a", parents)
    assert leads_to("a", "a", parents)
    assert not leads_to("a", "c", parents)
    assert not leads_to("x", "a", {"x": "y", "y": "x"})


def test_nobody_reports_to_themselves():
    assert makes_a_loop([], "a", "a", JAN, None)


def test_a_manager_cannot_report_to_their_own_team():
    lines = [Line("b", "a", JAN, None), Line("c", "b", JAN, None)]
    assert makes_a_loop(lines, "a", "c", MAR, None)
    assert not makes_a_loop(lines, "c", "a", MAR, None)


def test_only_the_days_of_the_new_row_count():
    lines = [Line("b", "a", JAN, date(2026, 6, 30)), Line("b", None, JUL, None)]
    assert makes_a_loop(lines, "a", "b", MAR, None)
    assert not makes_a_loop(lines, "a", "b", JUL, None)


def test_a_loop_that_a_planned_change_would_close_is_found():
    lines = [Line("b", None, JAN, date(2026, 6, 30)), Line("b", "a", JUL, None)]
    assert makes_a_loop(lines, "a", "b", MAR, None)
    assert not makes_a_loop(lines, "a", "b", MAR, date(2026, 6, 30))


def test_the_old_line_of_the_same_person_does_not_count():
    lines = [Line("a", "b", JAN, None), Line("b", None, JAN, None)]
    assert not makes_a_loop(lines, "a", "b", MAR, None)


@pytest.mark.parametrize("manager", [None])
def test_nobody_above_is_never_a_loop(manager):
    assert not makes_a_loop([Line("b", "a", JAN, None)], "a", manager, JAN, None)
