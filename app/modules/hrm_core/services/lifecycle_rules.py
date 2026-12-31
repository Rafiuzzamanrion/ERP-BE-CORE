"""What each lifecycle action may change, and what it does on its day."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from app.modules.hrm_core.constants import (
    EmployeeStatus,
    EmploymentType,
    LifecycleType,
)

PROBATION_END, CONTRACT_END = "probation_end_date", "contract_end_date"
# These are on the employee. All other fields are on the job.
EMPLOYEE_FIELDS = (PROBATION_END, CONTRACT_END)
FIELDS: dict[LifecycleType, tuple[str, ...]] = {
    LifecycleType.CONFIRMATION: ("employment_type",),
    LifecycleType.PROBATION_EXTENSION: (PROBATION_END,),
    LifecycleType.PROMOTION: ("designation_id", "grade_id"),
    LifecycleType.TRANSFER: (
        "department_id",
        "branch_id",
        "legal_entity_id",
        "cost_centre_id",
        "manager_employee_id",
    ),
    LifecycleType.GRADE_CHANGE: ("grade_id",),
    LifecycleType.EMPLOYMENT_TYPE_CHANGE: ("employment_type", CONTRACT_END),
    LifecycleType.CONTRACT_RENEWAL: (CONTRACT_END,),
}
_ON_PROBATION = (LifecycleType.CONFIRMATION, LifecycleType.PROBATION_EXTENSION)


@dataclass(frozen=True)
class Current:
    """The employee as they are on the first day of the change."""

    status: EmployeeStatus
    join_date: date
    # The furthest that probation can be extended to.
    last_probation_day: date
    values: dict[str, object]


def real_changes(changes: dict, values: dict) -> dict:
    return {k: v for k, v in changes.items() if v != values.get(k)}


def check(
    kind: LifecycleType, start: date, changes: dict, now: Current
) -> dict[str, str]:
    """What is wrong, by field. Empty means that it can be asked for."""
    allowed = FIELDS[kind]
    if unknown := changes.keys() - set(allowed):
        return dict.fromkeys(unknown, "This does not belong to the action")
    if start < now.join_date:
        return {"effective_from": "Choose a day from the joining date on"}
    if kind in _ON_PROBATION and now.status is not EmployeeStatus.PROBATION:
        return {"type": "Only for somebody on probation"}
    if (
        kind is LifecycleType.CONTRACT_RENEWAL
        and now.values["employment_type"] != EmploymentType.CONTRACT
    ):
        return {"type": "Only for somebody with a contract"}
    if kind is LifecycleType.CONFIRMATION:
        return {}
    changed = real_changes(changes, now.values)
    if not changed:
        return {allowed[0]: "Choose something new"}
    if kind is LifecycleType.PROBATION_EXTENSION:
        return _check_probation(changed[PROBATION_END], now)
    if kind is LifecycleType.CONTRACT_RENEWAL or (
        changed.get("employment_type") == EmploymentType.CONTRACT
    ):
        return _check_contract(changes.get(CONTRACT_END), start, kind, now)
    return {}


def _check_probation(end: date | None, now: Current) -> dict[str, str]:
    before = now.values[PROBATION_END]
    if end is None or (before and end <= before):
        return {PROBATION_END: "Choose a later day"}
    if end > now.last_probation_day:
        last = f"{now.last_probation_day:%d %b %Y}"
        return {PROBATION_END: f"Probation can last until {last} at most"}
    return {}


def _check_contract(
    end: date | None, start: date, kind: LifecycleType, now: Current
) -> dict[str, str]:
    before = now.values[CONTRACT_END]
    is_renewal = kind is LifecycleType.CONTRACT_RENEWAL
    if end is None or end <= start or (is_renewal and before and end <= before):
        return {CONTRACT_END: "Choose a later day"}
    return {}


def employee_changes(kind: LifecycleType, changes: dict) -> dict[str, object]:
    """What the action changes on the employee, besides their job."""
    if kind is LifecycleType.CONFIRMATION:
        return {"status": EmployeeStatus.ACTIVE}
    result = {name: changes[name] for name in EMPLOYEE_FIELDS if name in changes}
    if (
        "employment_type" in changes
        and changes["employment_type"] != EmploymentType.CONTRACT
    ):
        result[CONTRACT_END] = None
    return result


def carried[R](later: Sequence[R], field: str, old: object) -> list[R]:
    """The planned rows that only repeated the old value, so they get the new one."""
    result = []
    for row in later:
        if getattr(row, field) != old:
            break
        result.append(row)
    return result
