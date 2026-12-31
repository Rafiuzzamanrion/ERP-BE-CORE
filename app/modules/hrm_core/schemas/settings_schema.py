from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, Field, StringConstraints

from app.core.types import InputModel, Name, PublicModel
from app.modules.hrm_core.constants import DEFAULT_REMINDER_DAYS, CustomFieldType
from app.modules.hrm_core.services.employee_code_rules import check_pattern

Section = Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]


def _unique(options: list[str]) -> list[str]:
    return list(dict.fromkeys(options))


def _largest_first(days: list[int]) -> list[int]:
    return sorted(set(days), reverse=True)


Options = Annotated[list[Name], Field(max_length=100), AfterValidator(_unique)]
ReminderDays = Annotated[
    list[Annotated[int, Field(ge=0, le=365)]],
    Field(max_length=10),
    AfterValidator(_largest_first),
]


class HrmSettingsInput(InputModel):
    employee_code_pattern: Annotated[str, AfterValidator(check_pattern)]
    email_document_reminders: bool
    probation_months: int = Field(ge=0, le=24)
    probation_extension_months: int = Field(ge=0, le=24)
    confirmation_reminder_days: ReminderDays
    contract_reminder_days: ReminderDays


class HrmSettingsPublic(PublicModel):
    employee_code_pattern: str
    email_document_reminders: bool
    probation_months: int
    probation_extension_months: int
    confirmation_reminder_days: list[int]
    contract_reminder_days: list[int]
    next_employee_code: str
    document_max_bytes: int


class CustomFieldUpdate(InputModel):
    """The key and the type stay, because values are stored under them."""

    label: Name
    options: Options = Field(default_factory=list)
    required: bool = False
    section: Section = ""
    sort: int = Field(0, ge=0, le=1000)


class CustomFieldCreate(CustomFieldUpdate):
    type: CustomFieldType


class CustomFieldPublic(PublicModel):
    id: UUID
    key: str
    label: str
    type: CustomFieldType
    options: list[str]
    required: bool
    section: str
    sort: int
    archived_at: datetime | None


class DocumentTypeInput(InputModel):
    name: Name
    requires_number: bool = False
    requires_expiry: bool = False
    reminder_days: ReminderDays = Field(
        default_factory=lambda: list(DEFAULT_REMINDER_DAYS)
    )


class DocumentTypePublic(PublicModel):
    id: UUID
    name: str
    requires_number: bool
    requires_expiry: bool
    reminder_days: list[int]
    archived_at: datetime | None
