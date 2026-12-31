from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints

from app.core.pagination import ListQuery
from app.core.types import InputModel, PublicModel
from app.modules.hrm_core.constants import (
    DueKind,
    EmploymentType,
    LifecycleStatus,
    LifecycleType,
)
from app.modules.hrm_core.schemas.common_schema import PersonRef
from app.modules.hrm_core.schemas.employee_schema import Day

Reason = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)
]


class Changes(InputModel):
    """Only what changes. Which fields fit depends on the type."""

    legal_entity_id: UUID | None = None
    branch_id: UUID | None = None
    department_id: UUID | None = None
    designation_id: UUID | None = None
    grade_id: UUID | None = None
    cost_centre_id: UUID | None = None
    manager_employee_id: UUID | None = None
    employment_type: EmploymentType | None = None
    probation_end_date: Day | None = None
    contract_end_date: Day | None = None


class LifecycleCreate(InputModel):
    type: LifecycleType
    effective_from: Day
    changes: Changes = Field(default_factory=Changes)
    reason: Reason
    note: str = Field("", max_length=500)
    document_id: UUID | None = None


class LifecycleQuery(ListQuery):
    status: LifecycleStatus | None = None
    type: LifecycleType | None = None
    department_id: UUID | None = None
    search: str | None = Field(None, max_length=120)
    sort: Literal["effective_from", "-effective_from", "created_at", "-created_at"] = (
        "-effective_from"
    )


class DueQuery(ListQuery):
    kind: DueKind | None = None
    department_id: UUID | None = None
    search: str | None = Field(None, max_length=120)


class ChangePublic(PublicModel):
    """Before and after, with names instead of ids."""

    key: str
    kind: Literal["text", "date", "employment_type"]
    before: str | date | None
    value: str | date | None


class LifecyclePublic(PublicModel):
    id: UUID
    employee: PersonRef
    type: LifecycleType
    status: LifecycleStatus
    effective_from: date
    is_back_dated: bool = Field(description="It started before it was asked for")
    changes: list[ChangePublic]
    reason: str
    note: str
    document_id: UUID | None
    approval_request_id: UUID | None
    applied_at: datetime | None
    problem: str | None
    created_at: datetime
    created_by: str | None
    can_cancel: bool


class DuePublic(PublicModel):
    employee: PersonRef
    kind: DueKind
    due_on: date
    days_left: int
    department: str
    is_requested: bool = Field(description="An action for it is waiting already")
