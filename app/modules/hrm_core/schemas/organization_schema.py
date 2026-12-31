from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from app.core.timezone import BUSINESS_TIMEZONE
from app.core.types import InputModel, Name, Phone, PublicModel, TimezoneName
from app.modules.hrm_core.schemas.common_schema import (
    Address,
    Bin,
    Code,
    PersonRef,
    Ref,
    StateQuery,
    Tin,
    optional_text,
)

MAX_POISHA = 10**12


class OrgQuery(StateQuery):
    search: str | None = Field(None, max_length=120)
    sort: Literal["name", "-name", "code", "-code", "rank", "-rank"] = "name"


class LegalEntityInput(InputModel):
    """`tin` and `bin` that are empty keep their value: they come back masked."""

    name: Name
    short_name: optional_text(40) = None
    tin: Tin = None
    bin: Bin = None
    address: Address | None = None
    is_default: bool | None = None


class EntityNumberInput(InputModel):
    field: Literal["tin", "bin"]


class BranchInput(InputModel):
    name: Name
    code: Code
    legal_entity_id: UUID
    address: Address | None = None
    phone: Phone | None = None
    timezone: TimezoneName = BUSINESS_TIMEZONE


class DepartmentInput(InputModel):
    name: Name
    code: Code
    parent_id: UUID | None = None
    head_employee_id: UUID | None = None
    cost_centre_id: UUID | None = None


class DesignationInput(InputModel):
    name: Name
    grade_id: UUID | None = None


class GradeInput(InputModel):
    name: Name
    code: Code
    rank: int = Field(ge=0, le=1000)
    salary_min: int | None = Field(None, ge=0, le=MAX_POISHA)
    salary_max: int | None = Field(None, ge=0, le=MAX_POISHA)

    @model_validator(mode="after")
    def check_range(self) -> Self:
        if (
            self.salary_min is not None
            and self.salary_max is not None
            and self.salary_max < self.salary_min
        ):
            raise ValueError("The highest salary must not be below the lowest")
        return self


class CostCentreInput(InputModel):
    name: Name
    code: Code


class _OrgPublic(PublicModel):
    id: UUID
    name: str
    archived_at: datetime | None
    employee_count: int = Field(
        0, description="Everybody who has it now, or will get it"
    )


class LegalEntityPublic(_OrgPublic):
    short_name: str | None
    tin: str | None = Field(description="Masked")
    bin: str | None = Field(description="Masked")
    address: dict | None
    logo_url: str | None
    is_default: bool


class BranchPublic(_OrgPublic):
    code: str
    legal_entity: Ref
    address: dict | None
    phone: str | None
    timezone: str


class DepartmentPublic(_OrgPublic):
    code: str
    parent: Ref | None
    head: PersonRef | None
    cost_centre: Ref | None


class DesignationPublic(_OrgPublic):
    grade: Ref | None


class GradePublic(_OrgPublic):
    code: str
    rank: int
    salary_min: int | None
    salary_max: int | None


class CostCentrePublic(_OrgPublic):
    code: str


class DepartmentNode(PublicModel):
    id: UUID
    name: str
    code: str
    parent_id: UUID | None
    head: PersonRef | None
    employee_count: int


class OrgChartNode(PublicModel):
    """One employee. `manager_id` is another employee of the list, or nobody."""

    id: UUID
    manager_id: UUID | None
    name: str
    employee_code: str
    photo_url: str | None
    designation: str
    department: str
