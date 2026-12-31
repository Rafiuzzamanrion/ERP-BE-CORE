from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.modules.approvals.constants import StepMode, TaskStatus
from app.modules.approvals.registry import Context
from app.modules.approvals.services import approval_rules as rules
from app.modules.approvals.services.approval_rules import Assignment

A, B, C, D = (UUID(int=n) for n in range(1, 5))


@dataclass
class Workflow:
    name: str
    priority: int = 0
    active: bool = True
    is_default: bool = False
    conditions: dict = field(default_factory=dict)
    id: UUID = field(default_factory=uuid4)


DEFAULT = Workflow("default", is_default=True)


def picked(context: Context, *workflows: Workflow) -> str:
    return rules.pick(workflows, context).name


class TestPick:
    def test_the_default_takes_what_nothing_else_matches(self):
        other = Workflow("sales", 5, conditions={"department_ids": [str(A)]})
        assert picked(Context(department_id=B), other, DEFAULT) == "default"

    def test_the_highest_priority_wins_over_the_default(self):
        low, high = Workflow("low", 1), Workflow("high", 9)
        assert picked(Context(), DEFAULT, low, high) == "high"

    def test_an_inactive_one_is_never_picked(self):
        assert picked(Context(), Workflow("off", 9, active=False), DEFAULT) == "default"

    def test_equal_priorities_keep_the_older_one(self):
        old, new = Workflow("old", 1, id=A), Workflow("new", 1, id=B)
        assert picked(Context(), new, old) == "old"

    def test_without_any_it_is_an_error_and_not_an_approval(self):
        with pytest.raises(rules.NoWorkflow):
            rules.pick([Workflow("off", is_default=True, active=False)], Context())


@pytest.mark.parametrize(
    ("conditions", "context", "expected"),
    [
        ({}, Context(), True),
        ({"department_ids": []}, Context(), True),
        ({"department_ids": [str(A), str(B)]}, Context(department_id=B), True),
        ({"department_ids": [str(A)]}, Context(), False),
        ({"branch_ids": [str(A)]}, Context(branch_id=A), True),
        ({"branch_ids": [str(A)]}, Context(branch_id=B), False),
        ({"legal_entity_ids": [str(A)]}, Context(legal_entity_id=A), True),
        ({"subtypes": ["sick"]}, Context(subtype="sick"), True),
        ({"subtypes": ["sick"]}, Context(subtype="annual"), False),
        ({"amount_min": 100}, Context(amount=100), True),
        ({"amount_min": 100}, Context(amount=99), False),
        ({"amount_min": 100}, Context(), False),
        ({"amount_max": 100}, Context(amount=100), True),
        ({"amount_max": 100}, Context(amount=101), False),
        ({"amount_min": 0}, Context(amount=0), True),
        # Every condition must hold.
        (
            {"department_ids": [str(A)], "amount_min": 5},
            Context(department_id=A, amount=4),
            False,
        ),
    ],
)
def test_matches(conditions, context, expected):
    assert rules.matches(conditions, context) is expected


class TestAssign:
    def test_everybody_of_the_step(self):
        assert rules.assign([[A, B]], excluded=set(), delegates={}) == [
            Assignment(A),
            Assignment(B),
        ]

    def test_the_requester_is_dropped(self):
        assert rules.assign([[A, B]], excluded={A}, delegates={}) == [Assignment(B)]

    def test_an_empty_step_goes_to_the_next_group_with_somebody(self):
        groups = [[A], [], [A], [C]]
        assert rules.assign(groups, excluded={A}, delegates={}) == [Assignment(C)]

    def test_nobody_at_all_is_an_error(self):
        with pytest.raises(rules.NoApprover):
            rules.assign([[A], [A]], excluded={A}, delegates={})

    def test_a_delegate_takes_over_and_the_record_says_for_whom(self):
        assert rules.assign([[A]], excluded=set(), delegates={A: B}) == [
            Assignment(B, on_behalf_of=A)
        ]

    def test_a_delegate_who_may_not_decide_leaves_it_to_the_approver(self):
        assert rules.assign([[A]], excluded={B}, delegates={A: B}) == [Assignment(A)]

    def test_delegation_does_not_go_on_to_a_third_person(self):
        result = rules.assign([[A]], excluded=set(), delegates={A: B, B: C})
        assert result == [Assignment(B, on_behalf_of=A)]

    def test_one_person_gets_one_task(self):
        result = rules.assign([[A, B, C]], excluded=set(), delegates={A: B, C: B})
        assert result == [Assignment(B)]


@pytest.mark.parametrize(
    ("mode", "statuses", "expected"),
    [
        (StepMode.ANY_ONE, [TaskStatus.APPROVED, TaskStatus.OPEN], True),
        (StepMode.ANY_ONE, [TaskStatus.EXPIRED, TaskStatus.OPEN], False),
        (StepMode.ALL, [TaskStatus.APPROVED, TaskStatus.OPEN], False),
        (StepMode.ALL, [TaskStatus.APPROVED, TaskStatus.APPROVED], True),
        # The task of somebody who was too late went to somebody else.
        (StepMode.ALL, [TaskStatus.EXPIRED, TaskStatus.APPROVED], True),
        (StepMode.ALL, [TaskStatus.EXPIRED], False),
    ],
)
def test_is_step_done(mode, statuses, expected):
    assert rules.is_step_done(mode, statuses) is expected


@pytest.mark.parametrize(("hours", "expected"), [(23.9, False), (24, True), (50, True)])
def test_is_older_than(hours, expected):
    now = datetime(2026, 12, 30, 12, tzinfo=UTC)
    assert rules.is_older_than(now - timedelta(hours=hours), 24, now) is expected


@dataclass
class Delegation:
    user_id: UUID
    delegate_user_id: UUID
    starts_on: date = date(2026, 12, 1)
    ends_on: date = date(2026, 12, 10)
    subject_types: list = field(default_factory=list)


class TestDelegation:
    @pytest.mark.parametrize(
        ("day", "expected"),
        [(1, {A: B}), (10, {A: B}), (11, {})],
    )
    def test_counts_on_its_own_days(self, day, expected):
        on = date(2026, 12, day)
        assert rules.delegates_on([Delegation(A, B)], on, "x") == expected

    def test_counts_for_its_own_subject_types(self):
        rows = [Delegation(A, B, subject_types=["leave"]), Delegation(C, D)]
        day = date(2026, 12, 5)
        assert rules.delegates_on(rows, day, "leave") == {A: B, C: D}
        assert rules.delegates_on(rows, day, "loan") == {C: D}

    @pytest.mark.parametrize(
        ("days", "types", "expected"),
        [
            ((10, 20), [], True),
            ((11, 20), [], False),
            ((1, 2), ["leave"], True),
        ],
    )
    def test_overlaps(self, days, types, expected):
        first = Delegation(A, B)
        second = Delegation(
            A, C, date(2026, 12, days[0]), date(2026, 12, days[1]), types
        )
        assert rules.overlaps(first, second) is expected

    def test_different_subject_types_do_not_overlap(self):
        first = Delegation(A, B, subject_types=["leave"])
        second = Delegation(A, C, subject_types=["loan"])
        assert not rules.overlaps(first, second)
