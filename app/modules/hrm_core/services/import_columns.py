"""The columns of the file that employees are imported from."""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

from app.modules.hrm_core.constants import (
    BloodGroup,
    CustomFieldType,
    EmployeeStatus,
    EmploymentType,
    FestivalGroup,
    Gender,
    MaritalStatus,
)
from app.modules.hrm_core.services.custom_field_rules import FieldRule

DATE_NOTE = "A date, such as 2026-01-31 or 31/01/2026."


class Kind(StrEnum):
    TEXT = "text"
    DATE = "date"
    CHOICE = "choice"
    # The code or the name of a branch, department and so on.
    REF = "ref"
    NUMBER = "number"
    YES_NO = "yes_no"


@dataclass(frozen=True)
class Column:
    """`key` is a field of EmployeeCreate, with dots for what is inside another."""

    key: str
    label: str
    note: str = ""
    kind: Kind = Kind.TEXT
    required: bool = False
    choices: tuple[str, ...] = ()

    @property
    def heading(self) -> str:
        return f"{self.label} *" if self.required else self.label


def _choice(key: str, label: str, values: Iterable[str], *, required=False) -> Column:
    return Column(
        key, label, "Choose from the list.", Kind.CHOICE, required, tuple(values)
    )


def _address(key: str, label: str) -> list[Column]:
    return [
        Column(f"{key}.{part}", f"{label}: {name}")
        for part, name in (
            ("line", "house and road"),
            ("area", "area"),
            ("upazila", "upazila"),
            ("district", "district"),
            ("postcode", "postcode"),
        )
    ]


COLUMNS = (
    Column(
        "employee_code",
        "Employee code",
        "Leave it empty to get the next free code. Needed if others in this file "
        "report to this person.",
    ),
    Column("first_name", "First name", required=True),
    Column("last_name", "Last name"),
    Column("name_bn", "Name in Bangla"),
    Column("join_date", "Joining date", DATE_NOTE, Kind.DATE, required=True),
    _choice(
        "status",
        "Status",
        (EmployeeStatus.ONBOARDING, EmployeeStatus.PROBATION, EmployeeStatus.ACTIVE),
        required=True,
    ),
    _choice("employment_type", "Employment type", EmploymentType, required=True),
    Column(
        "branch",
        "Branch",
        "The code from the sheet Codes. The legal entity comes with the branch.",
        Kind.REF,
        required=True,
    ),
    Column(
        "department",
        "Department",
        "The code from the sheet Codes.",
        Kind.REF,
        required=True,
    ),
    Column(
        "designation",
        "Designation",
        "The name from the sheet Codes.",
        Kind.REF,
        required=True,
    ),
    Column("grade", "Grade", "The code from the sheet Codes.", Kind.REF),
    Column("cost_centre", "Cost centre", "The code from the sheet Codes.", Kind.REF),
    Column(
        "manager",
        "Manager",
        "The employee code of the manager: somebody in the company, or in this file.",
    ),
    Column("contract_end_date", "Contract ends on", DATE_NOTE, Kind.DATE),
    Column("work_email", "Work email"),
    Column("personal_email", "Personal email"),
    Column("phone", "Phone", "Such as 01712345678."),
    Column("alternate_phone", "Other phone", "Such as 01712345678."),
    Column("date_of_birth", "Date of birth", DATE_NOTE, Kind.DATE),
    _choice("gender", "Gender", Gender),
    _choice("marital_status", "Marital status", MaritalStatus),
    _choice("blood_group", "Blood group", BloodGroup),
    _choice("festival_group", "Festival group", FestivalGroup),
    Column("nid", "NID", "10, 13 or 17 digits. Keep the cell formatted as text."),
    Column("tin", "TIN", "12 digits. Keep the cell formatted as text."),
    Column("passport_number", "Passport number"),
    *_address("present_address", "Present address"),
    *_address("permanent_address", "Permanent address"),
    Column("contact.name", "Emergency contact: name"),
    Column("contact.relation", "Emergency contact: relation"),
    Column("contact.phone", "Emergency contact: phone"),
)
_CUSTOM_KINDS = {
    CustomFieldType.TEXT: (Kind.TEXT, ""),
    CustomFieldType.NUMBER: (Kind.NUMBER, "A number."),
    CustomFieldType.DATE: (Kind.DATE, DATE_NOTE),
    CustomFieldType.BOOLEAN: (Kind.YES_NO, "Yes or No."),
    CustomFieldType.SELECT: (Kind.CHOICE, "Choose from the list."),
}


def all_columns(fields: Iterable[FieldRule], labels: dict[str, str]) -> list[Column]:
    """With the company's own fields at the end."""
    custom = []
    for field in fields:
        if field.archived:
            continue
        kind, note = _CUSTOM_KINDS[field.type]
        custom.append(
            Column(
                f"custom.{field.key}",
                labels[field.key],
                note,
                kind,
                field.required,
                field.options,
            )
        )
    return [*COLUMNS, *custom]
