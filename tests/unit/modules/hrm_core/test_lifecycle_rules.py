from dataclasses import dataclass
from datetime import date

import pytest

from app.core.timezone import add_months
from app.modules.hrm_core.constants import EmployeeStatus, EmploymentType
from app.modules.hrm_core.constants import LifecycleType as Kind
from app.modules.hrm_core.services import lifecycle_rules as rules
from app.modules.hrm_core.services.lifecycle_rules import Current

JOINED = date(2026, 1, 1)
START = date(2026, 6, 1)


def current(**changes) -> Current:
    values = {
        "status": EmployeeStatus.PROBATION,
        "join_date": JOINED,
        "last_probation_day": date(2026, 10, 1),
        "values": {
            "designation_id": "engineer",
            "grade_id": "g4",
            "department_id": "eng",
            "employment_type": EmploymentType.PERMANENT,
            "probation_end_date": date(2026, 7, 1),
            "contract_end_date": None,
        }
        | changes.pop("values", {}),
    }
    return Current(**values | changes)


CONTRACT = {
    "employment_type": EmploymentType.CONTRACT,
    "contract_end_date": date(2026, 8, 1),
}


@pytest.mark.parametrize(
    ("kind", "changes", "now", "wrong"),
    [
        (Kind.CONFIRMATION, {}, {}, set()),
        (Kind.CONFIRMATION, {}, {"status": EmployeeStatus.ACTIVE}, {"type"}),
        (Kind.PROBATION_EXTENSION, {"probation_end_date": date(2026, 9, 1)}, {}, set()),
        (Kind.PROBATION_EXTENSION, {}, {}, {"probation_end_date"}),
        (
            Kind.PROBATION_EXTENSION,
            {"probation_end_date": date(2026, 6, 30)},
            {},
            {"probation_end_date"},
        ),
        (
            Kind.PROBATION_EXTENSION,
            {"probation_end_date": date(2026, 10, 2)},
            {},
            {"probation_end_date"},
        ),
        (
            Kind.PROBATION_EXTENSION,
            {"probation_end_date": date(2026, 9, 1)},
            {"status": EmployeeStatus.ACTIVE},
            {"type"},
        ),
        (Kind.PROMOTION, {"designation_id": "lead"}, {}, set()),
        (Kind.PROMOTION, {"grade_id": "g3"}, {}, set()),
        (Kind.PROMOTION, {}, {}, {"designation_id"}),
        (Kind.PROMOTION, {"designation_id": "engineer"}, {}, {"designation_id"}),
        (Kind.PROMOTION, {"department_id": "hr"}, {}, {"department_id"}),
        (Kind.TRANSFER, {"department_id": "hr"}, {}, set()),
        (Kind.TRANSFER, {"manager_employee_id": None}, {}, {"department_id"}),
        (Kind.GRADE_CHANGE, {"grade_id": "g3"}, {}, set()),
        (Kind.GRADE_CHANGE, {"grade_id": "g4"}, {}, {"grade_id"}),
        (
            Kind.EMPLOYMENT_TYPE_CHANGE,
            {"employment_type": EmploymentType.PART_TIME},
            {},
            set(),
        ),
        (
            Kind.EMPLOYMENT_TYPE_CHANGE,
            {"employment_type": EmploymentType.CONTRACT},
            {},
            {"contract_end_date"},
        ),
        (Kind.EMPLOYMENT_TYPE_CHANGE, CONTRACT, {}, set()),
        (
            Kind.CONTRACT_RENEWAL,
            {"contract_end_date": date(2027, 8, 1)},
            {"values": CONTRACT},
            set(),
        ),
        (
            Kind.CONTRACT_RENEWAL,
            {"contract_end_date": date(2026, 8, 1)},
            {"values": CONTRACT},
            {"contract_end_date"},
        ),
        (
            Kind.CONTRACT_RENEWAL,
            {"contract_end_date": date(2027, 8, 1)},
            {},
            {"type"},
        ),
    ],
)
def test_check(kind, changes, now, wrong):
    assert rules.check(kind, START, changes, current(**now)).keys() == wrong


def test_nothing_starts_before_somebody_joined():
    errors = rules.check(Kind.CONFIRMATION, date(2025, 12, 31), {}, current())
    assert errors.keys() == {"effective_from"}


def test_a_contract_ends_after_the_change():
    changes = CONTRACT | {"contract_end_date": START}
    errors = rules.check(Kind.EMPLOYMENT_TYPE_CHANGE, START, changes, current())
    assert errors.keys() == {"contract_end_date"}


def test_only_real_changes_are_kept():
    changes = {"department_id": "eng", "branch_id": "ctg"}
    assert rules.real_changes(changes, current().values) == {"branch_id": "ctg"}


@pytest.mark.parametrize(
    ("kind", "changes", "expected"),
    [
        (Kind.CONFIRMATION, {}, {"status": EmployeeStatus.ACTIVE}),
        (
            Kind.PROBATION_EXTENSION,
            {"probation_end_date": START},
            {"probation_end_date": START},
        ),
        (
            Kind.CONTRACT_RENEWAL,
            {"contract_end_date": START},
            {"contract_end_date": START},
        ),
        (
            Kind.EMPLOYMENT_TYPE_CHANGE,
            CONTRACT,
            {"contract_end_date": date(2026, 8, 1)},
        ),
        # Somebody permanent has no contract that ends.
        (
            Kind.EMPLOYMENT_TYPE_CHANGE,
            {"employment_type": EmploymentType.PERMANENT},
            {"contract_end_date": None},
        ),
        (Kind.PROMOTION, {"grade_id": "g3"}, {}),
    ],
)
def test_what_changes_on_the_employee(kind, changes, expected):
    assert rules.employee_changes(kind, changes) == expected


@dataclass
class Row:
    department_id: str
    grade_id: str = "g4"


def test_later_rows_carry_a_change_on_until_they_have_their_own():
    later = [Row("eng"), Row("eng"), Row("sales"), Row("eng")]
    assert rules.carried(later, "department_id", "eng") == later[:2]
    assert rules.carried(later, "grade_id", "g4") == later
    assert rules.carried([], "grade_id", "g4") == []


@pytest.mark.parametrize(
    ("day", "months", "expected"),
    [
        (date(2026, 1, 1), 6, date(2026, 7, 1)),
        (date(2026, 8, 31), 6, date(2027, 2, 28)),
        (date(2026, 12, 15), 1, date(2027, 1, 15)),
        (date(2026, 5, 5), 0, date(2026, 5, 5)),
    ],
)
def test_add_months(day, months, expected):
    assert add_months(day, months) == expected
