from datetime import date, datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator

from app.core.pagination import ListQuery
from app.core.types import InputModel, Name, PublicModel
from app.modules.approvals.constants import (
    MAX_LINE_LEVEL,
    MAX_STEPS,
    ApproverKind,
    EscalateTo,
    RequestStatus,
    StepMode,
    TaskStatus,
)

Comment = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]
Hours = Annotated[int, Field(ge=1, le=24 * 30)]
Amount = Annotated[int, Field(ge=0, le=10**15)]
Ids = Annotated[list[UUID], Field(max_length=200)]


class PersonName(PublicModel):
    id: UUID
    name: str


class SubjectTypePublic(PublicModel):
    code: str
    name: str
    module: str


# --- Workflows ---------------------------------------------------------------------


class Conditions(InputModel):
    """Empty lists and amounts match everything. Amounts are in poisha."""

    department_ids: Ids = Field(default_factory=list)
    branch_ids: Ids = Field(default_factory=list)
    legal_entity_ids: Ids = Field(default_factory=list)
    subtypes: list[Name] = Field(default_factory=list, max_length=50)
    amount_min: Amount | None = None
    amount_max: Amount | None = None

    @model_validator(mode="after")
    def _check_amounts(self) -> Self:
        if (
            self.amount_min is not None
            and self.amount_max is not None
            and self.amount_min > self.amount_max
        ):
            raise ValueError("The lowest amount is above the highest")
        return self

    def stored(self) -> dict:
        """Only what is set, so that "no conditions" is an empty object."""
        values = self.model_dump(mode="json")
        return {k: v for k, v in values.items() if v not in (None, [])}


class StepInput(InputModel):
    approver_kind: ApproverKind
    line_level: int | None = Field(None, ge=1, le=MAX_LINE_LEVEL)
    approver_ref: UUID | None = None
    mode: StepMode = StepMode.ANY_ONE
    escalate_after_hours: Hours | None = None
    escalate_to: EscalateTo | None = None
    escalate_to_ref: UUID | None = None

    @model_validator(mode="after")
    def _check_refs(self) -> Self:
        if self.approver_kind is ApproverKind.LINE_MANAGER:
            self.line_level = self.line_level or 1
        elif self.line_level is not None:
            raise ValueError("Only a line manager has a level")
        needs_ref = self.approver_kind in (ApproverKind.ROLE, ApproverKind.USER)
        if needs_ref != (self.approver_ref is not None):
            raise ValueError("Choose the role or the person who approves")
        if (self.escalate_to is None) != (self.escalate_to_ref is None):
            raise ValueError("Choose the role or the person it goes to")
        return self


class WorkflowUpdate(InputModel):
    name: Name
    active: bool = True
    priority: int = Field(0, ge=0, le=1000)
    conditions: Conditions = Field(default_factory=Conditions)
    steps: list[StepInput] = Field(min_length=1, max_length=MAX_STEPS)


class WorkflowCreate(WorkflowUpdate):
    subject_type: str = Field(max_length=80)


class StepPublic(PublicModel):
    position: int
    approver_kind: ApproverKind
    line_level: int | None
    approver_ref: UUID | None
    approver_name: str | None
    mode: StepMode
    escalate_after_hours: int | None
    escalate_to: EscalateTo | None
    escalate_to_ref: UUID | None
    escalate_to_name: str | None


class WorkflowPublic(PublicModel):
    id: UUID
    subject_type: str
    name: str
    active: bool
    priority: int
    conditions: Conditions
    is_default: bool
    steps: list[StepPublic]


class PreviewInput(InputModel):
    subject_type: str = Field(max_length=80)
    employee_id: UUID
    amount: Amount | None = None


class PreviewStep(PublicModel):
    position: int
    mode: StepMode
    people: list[PersonName]


class Preview(PublicModel):
    workflow_id: UUID
    workflow_name: str
    steps: list[PreviewStep]


class SettingsInput(InputModel):
    reminder_hours: Hours
    escalation_hours: Hours
    email_notifications: bool


class SettingsPublic(PublicModel):
    reminder_hours: int
    escalation_hours: int
    email_notifications: bool


# --- Requests ----------------------------------------------------------------------


class TaskQuery(ListQuery):
    search: str | None = Field(None, max_length=120)


class RequestQuery(TaskQuery):
    status: RequestStatus | None = None
    view: Literal["mine", "all"] = "mine"


class RequestItem(PublicModel):
    id: UUID
    subject_type: str
    subject_name: str
    subject_id: UUID
    summary: str
    status: RequestStatus
    requested_by: PersonName
    current_position: int
    step_count: int
    created_at: datetime
    decided_at: datetime | None


class TaskItem(PublicModel):
    """Something that waits for the caller."""

    id: UUID
    request: RequestItem
    on_behalf_of: PersonName | None
    is_escalated: bool
    created_at: datetime


class Decision(PublicModel):
    person: PersonName
    on_behalf_of: PersonName | None
    status: TaskStatus
    comment: str
    decided_at: datetime | None


class RequestStep(PublicModel):
    position: int
    approver_kind: ApproverKind
    line_level: int | None
    role_name: str | None
    mode: StepMode
    state: Literal["done", "current", "upcoming", "rejected", "stopped"]
    decisions: list[Decision]


class FactPublic(PublicModel):
    key: str
    kind: str
    value: str | date | None
    before: str | date | None


class RequestDetail(RequestItem):
    employee_id: UUID | None
    facts: list[FactPublic]
    steps: list[RequestStep]
    my_task_id: UUID | None = Field(description="Set when the caller can decide now")
    can_withdraw: bool


class DecideInput(InputModel):
    approve: bool
    comment: Comment = ""


# --- Delegations -------------------------------------------------------------------


class PeopleQuery(ListQuery):
    search: str | None = Field(None, max_length=120)


class DelegationInput(InputModel):
    user_id: UUID | None = Field(None, description="Empty means the caller")
    delegate_user_id: UUID
    starts_on: date
    ends_on: date
    subject_types: list[str] = Field(default_factory=list, max_length=50)
    reason: Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)] = (
        ""
    )


class DelegationPublic(PublicModel):
    id: UUID
    user: PersonName
    delegate: PersonName
    starts_on: date
    ends_on: date
    subject_types: list[str]
    reason: str
    is_active: bool = Field(description="Today is one of its days")
