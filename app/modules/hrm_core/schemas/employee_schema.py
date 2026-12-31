from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, Field, StringConstraints

from app.core.pagination import ListQuery
from app.core.types import Email, InputModel, Name, Phone, PublicModel
from app.modules.hrm_core.constants import (
    BloodGroup,
    EmployeeStatus,
    EmploymentType,
    FestivalGroup,
    Gender,
    JobReason,
    MaritalStatus,
)
from app.modules.hrm_core.schemas.common_schema import (
    Address,
    Nid,
    PassportNumber,
    PersonRef,
    Ref,
    Tin,
    optional_text,
)

LastName = Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]
# The other two come with the lifecycle actions.
SettableStatus = Literal[
    EmployeeStatus.ONBOARDING, EmployeeStatus.PROBATION, EmployeeStatus.ACTIVE
]


def _sensible_date(value: date) -> date:
    if not 1900 <= value.year <= 2100:
        raise ValueError("Enter a date between 1900 and 2100")
    return value


Day = Annotated[date, AfterValidator(_sensible_date)]


class JobInput(InputModel):
    legal_entity_id: UUID
    branch_id: UUID
    department_id: UUID
    designation_id: UUID
    grade_id: UUID | None = None
    cost_centre_id: UUID | None = None
    manager_employee_id: UUID | None = None
    employment_type: EmploymentType


class JobChange(JobInput):
    """A day until today is a correction. A later one is a planned change."""

    effective_from: Day
    note: str = Field("", max_length=500)


class _Personal(InputModel):
    last_name: LastName = ""
    name_bn: optional_text(240) = None
    user_id: UUID | None = None
    work_email: Email | None = None
    personal_email: Email | None = None
    phone: Phone | None = None
    alternate_phone: Phone | None = None
    date_of_birth: Day | None = None
    gender: Gender | None = None
    marital_status: MaritalStatus | None = None
    blood_group: BloodGroup | None = None
    festival_group: FestivalGroup | None = None
    nid: Nid = None
    tin: Tin = None
    passport_number: PassportNumber = None
    present_address: Address | None = None
    permanent_address: Address | None = None
    contract_end_date: Day | None = None


class EmployeeCreate(_Personal):
    first_name: Name
    join_date: Day
    status: SettableStatus
    job: JobInput
    custom: dict[str, object] = Field(default_factory=dict, max_length=100)
    contacts: list[ContactInput] = Field(default_factory=list, max_length=10)


class EmployeeUpdate(_Personal):
    """Fields that are left out stay as they are."""

    first_name: Name | None = None
    join_date: Day | None = None
    status: SettableStatus | None = None
    custom: dict[str, object] | None = Field(None, max_length=100)


class ContactInput(InputModel):
    name: Name
    relation: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)
    ]
    phone: Phone
    address: optional_text(500) = None


class NumberInput(InputModel):
    field: Literal["nid", "tin", "passport_number"]


class EmployeeFilter(InputModel):
    search: str | None = Field(None, max_length=120)
    department_id: UUID | None = None
    branch_id: UUID | None = None
    legal_entity_id: UUID | None = None
    status: EmployeeStatus | None = None
    employment_type: EmploymentType | None = None
    sort: Literal[
        "name", "-name", "employee_code", "-employee_code", "join_date", "-join_date"
    ] = "name"


class EmployeeListQuery(ListQuery, EmployeeFilter):
    pass


type ExportColumn = Literal[
    "name",
    "employee_code",
    "work_email",
    "phone",
    "department",
    "designation",
    "branch",
    "legal_entity",
    "manager",
    "status",
    "employment_type",
    "join_date",
]


class EmployeeExportQuery(EmployeeFilter):
    columns: str = Field(max_length=300, description="Names with commas between them")


class JobPublic(PublicModel):
    id: UUID
    effective_from: date
    effective_to: date | None
    legal_entity: Ref
    branch: Ref
    department: Ref
    designation: Ref
    grade: Ref | None
    cost_centre: Ref | None
    manager: PersonRef | None
    employment_type: EmploymentType
    reason: JobReason
    note: str


class JobHistoryRow(JobPublic):
    state: Literal["past", "current", "planned"]
    can_cancel: bool
    created_at: datetime
    created_by: str | None


class EmployeeListItem(PublicModel):
    id: UUID
    employee_code: str
    name: str
    photo_url: str | None
    work_email: str | None
    phone: str | None
    status: EmployeeStatus
    join_date: date
    job: JobPublic = Field(description="Today's, or the first one if that is later")


class EmployeePublic(EmployeeListItem):
    """`nid`, `tin` and `passport_number` are masked."""

    user_id: UUID | None
    first_name: str
    last_name: str
    name_bn: str | None
    personal_email: str | None
    alternate_phone: str | None
    date_of_birth: date | None
    gender: Gender | None
    marital_status: MaritalStatus | None
    blood_group: BloodGroup | None
    festival_group: FestivalGroup | None
    nid: str | None
    tin: str | None
    passport_number: str | None
    present_address: dict | None
    permanent_address: dict | None
    probation_end_date: date | None
    contract_end_date: date | None
    custom: dict
    can_delete: bool
    created_at: datetime


class ContactPublic(PublicModel):
    id: UUID
    name: str
    relation: str
    phone: str
    address: str | None
