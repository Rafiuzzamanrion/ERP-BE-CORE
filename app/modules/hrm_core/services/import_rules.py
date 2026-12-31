"""Checks a file of employees, without the database.

A message never repeats the value: messages are stored, and values can be personal.
"""

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from uuid import UUID

from pydantic import ValidationError

from app.core.timezone import add_months
from app.modules.hrm_core.constants import EmployeeStatus, EmploymentType
from app.modules.hrm_core.schemas.employee_schema import EmployeeCreate
from app.modules.hrm_core.services import custom_field_rules
from app.modules.hrm_core.services.custom_field_rules import FieldRule
from app.modules.hrm_core.services.import_columns import Column, Kind
from app.modules.hrm_core.services.reporting_rules import leads_to

_CODE = re.compile(r"[\w./-]{1,40}")
# Excel keeps this many digits of a number and turns the others into zeros.
EXACT_DIGITS = 15
# The last column of the file with errors, which people correct and upload again.
ERRORS_HEADING = "Errors"
_YES_NO = {
    "yes": True,
    "true": True,
    "1": True,
    "no": False,
    "false": False,
    "0": False,
}
# Columns that say which field of the job they fill.
_JOB = ("department", "designation", "grade", "cost_centre")


class _WrongCellError(Exception):
    pass


@dataclass(frozen=True)
class Issue:
    column: str
    message: str


@dataclass
class CheckedRow:
    row: int
    code: str | None
    # Set only if the row has no errors.
    data: EmployeeCreate | None = None
    # As written. Then, once found, somebody who is an employee already.
    manager_code: str | None = None
    manager_id: UUID | None = None
    email: str | None = None
    nid: str | None = None
    errors: list[Issue] = field(default_factory=list)
    warnings: list[Issue] = field(default_factory=list)

    def refuse(self, column: str, message: str) -> None:
        self.errors.append(Issue(column, message))
        self.data = None


@dataclass(frozen=True)
class Lookups:
    """What the file may refer to. All names are in lower case."""

    refs: dict[str, dict[str, UUID]]
    branch_entities: dict[UUID, UUID]
    employees: dict[str, UUID]
    fields: Sequence[FieldRule]
    probation_months: int
    today: date


@dataclass(frozen=True)
class Headings:
    """`columns` has None for an empty heading."""

    columns: list[Column | None]
    unknown: list[str]
    repeated: list[str]
    missing: list[str]


def match_headings(cells: Sequence[object], columns: Iterable[Column]) -> Headings:
    columns = list(columns)
    known = {c.key.casefold(): c for c in columns} | {
        c.label.casefold(): c for c in columns
    }
    found, unknown, repeated = [], [], []
    for cell in cells:
        text = "" if cell is None else str(cell).strip()
        if text.casefold() == ERRORS_HEADING.casefold():
            text = ""
        column = known.get(text.removesuffix("*").strip().casefold())
        if text and column is None:
            unknown.append(text[:60])
        elif column and column in found:
            repeated.append(text[:60])
        found.append(column)
    missing = [c.label for c in columns if c.required and c not in found]
    return Headings(found, unknown, repeated, missing)


# --- One row ---------------------------------------------------------------------------


def _text(value: object) -> str:
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, int) and len(str(abs(value))) > EXACT_DIGITS:
        raise _WrongCellError("Format the cell as text and enter the number again")
    if isinstance(value, datetime):
        value = value.date()
    return str(value).strip()


def _date(value: object) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    text = _text(value)
    if match := re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", text):
        day, month, year = map(int, match.groups())
        text = f"{year}-{month:02}-{day:02}"
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        raise _WrongCellError("Enter a date such as 2026-01-31") from None


def _number(value: object) -> int | float:
    if isinstance(value, int | float) and not isinstance(value, bool):
        return value
    text = _text(value)
    try:
        return int(text) if re.fullmatch(r"-?\d+", text) else float(text)
    except ValueError:
        raise _WrongCellError("Enter a number") from None


def _choice(value: object, column: Column) -> str:
    def plain(text: str) -> str:
        return text.casefold().replace("_", " ")

    wanted = plain(_text(value))
    for choice in column.choices:
        if plain(choice) == wanted:
            return str(choice)
    raise _WrongCellError("Choose one from the list")


def _yes_no(value: object) -> bool:
    answer = _YES_NO.get(_text(value).casefold())
    if answer is None:
        raise _WrongCellError("Enter Yes or No")
    return answer


def _read(value: object, column: Column, lookups: Lookups) -> object:
    match column.kind:
        case Kind.DATE:
            return _date(value)
        case Kind.NUMBER:
            return _number(value)
        case Kind.YES_NO:
            return _yes_no(value)
        case Kind.CHOICE:
            return _choice(value, column)
        case Kind.REF:
            found = lookups.refs[column.key].get(_text(value).casefold())
            if found is None:
                raise _WrongCellError("Not in the sheet Codes")
            return found
    return _text(value)


def check_row(
    number: int, cells: dict[str, object], columns: Iterable[Column], lookups: Lookups
) -> CheckedRow:
    """The checks that need no other row."""
    row = CheckedRow(number, None)
    values: dict[str, object] = {}
    for column in columns:
        cell = cells.get(column.key)
        if cell is None or (isinstance(cell, str) and not cell.strip()):
            if column.required:
                row.refuse(column.key, "Required")
            continue
        try:
            values[column.key] = _read(cell, column, lookups)
        except _WrongCellError as exc:
            row.refuse(column.key, str(exc))
    row.manager_code = values.pop("manager", None)
    if code := values.pop("employee_code", None):
        if not _CODE.fullmatch(code):
            row.refuse(
                "employee_code",
                "Use letters, digits and - / _ . only, 40 characters at most",
            )
        else:
            # Only a code that has the right form is safe to store and show.
            row.code = code
            if code.casefold() in lookups.employees:
                row.refuse("employee_code", "Another employee has this code")
    custom = {
        key.removeprefix("custom."): values.pop(key)
        for key in list(values)
        if key.startswith("custom.")
    }
    clean, wrong = custom_field_rules.check(custom, lookups.fields, {})
    seen = {issue.column for issue in row.errors}
    for key, message in wrong.items():
        if f"custom.{key}" not in seen:
            row.refuse(f"custom.{key}", message)
    data = _build(row, _nested(values, lookups) | {"custom": clean})
    if data:
        row.email, row.nid = data.work_email, data.nid
        row.warnings = _warnings(data, lookups)
        row.data = None if row.errors else data
    return row


def _nested(values: dict[str, object], lookups: Lookups) -> dict:
    """From "present_address.line" and "branch" to the body of the API."""
    body: dict = {}
    groups: dict[str, dict] = defaultdict(dict)
    job: dict = {}
    for key, value in values.items():
        group, _, name = key.rpartition(".")
        if group:
            groups[group][name] = value
        elif key in _JOB:
            job[f"{key}_id"] = value
        elif key == "branch":
            job |= {
                "branch_id": value,
                "legal_entity_id": lookups.branch_entities[value],
            }
        elif key == "employment_type":
            job[key] = value
        else:
            body[key] = value
    if contact := groups.pop("contact", None):
        body["contacts"] = [contact]
    return body | groups | {"job": job}


def _column_of(place: tuple) -> str:
    """The column for a place in the body of the API."""
    names = [str(part) for part in place if not isinstance(part, int)]
    if names[0] == "job":
        return names[-1].removesuffix("_id").replace("legal_entity", "branch")
    if names[0] == "contacts":
        return f"contact.{names[-1]}"
    return ".".join(names)


def _build(row: CheckedRow, body: dict) -> EmployeeCreate | None:
    try:
        return EmployeeCreate.model_validate(body)
    except ValidationError as exc:
        seen = {issue.column for issue in row.errors}
        for error in exc.errors(include_input=False, include_url=False):
            column = _column_of(error["loc"])
            if column not in seen:
                seen.add(column)
                message = error["msg"].removeprefix("Value error, ")
                is_missing = error["type"] == "missing"
                row.refuse(column, "Required" if is_missing else message)
    return None


def _warnings(data: EmployeeCreate, lookups: Lookups) -> list[Issue]:
    found = []
    if (
        data.status is EmployeeStatus.PROBATION
        and add_months(data.join_date, lookups.probation_months) < lookups.today
    ):
        found.append(Issue("join_date", "The probation has ended already"))
    if data.job.employment_type is EmploymentType.CONTRACT:
        if data.contract_end_date is None:
            found.append(Issue("contract_end_date", "The contract has no end date"))
        elif data.contract_end_date < lookups.today:
            found.append(Issue("contract_end_date", "The contract has ended already"))
    return found


# --- Rows together ---------------------------------------------------------------------


def check_duplicates(
    rows: Iterable[CheckedRow],
    taken_emails: set[str],
    taken_nids: set[str],
    nid_index: Callable[[str], str],
) -> None:
    """NIDs of employees are encrypted, so `taken_nids` has their blind indexes."""
    rows = list(rows)
    codes = Counter(row.code.casefold() for row in rows if row.code)
    emails = Counter(row.email for row in rows if row.email)
    nids = Counter(row.nid for row in rows if row.nid)
    for row in rows:
        if row.code and codes[row.code.casefold()] > 1:
            row.refuse("employee_code", "More than once in this file")
        if row.email and emails[row.email] > 1:
            row.refuse("work_email", "More than once in this file")
        elif row.email in taken_emails:
            row.refuse("work_email", "Another employee has this email")
        if row.nid and nids[row.nid] > 1:
            row.refuse("nid", "More than once in this file")
        elif row.nid and nid_index(row.nid) in taken_nids:
            row.refuse("nid", "Another employee has this NID")


def check_managers(rows: Iterable[CheckedRow], employees: dict[str, UUID]) -> None:
    """Call it last: nobody is imported without their manager."""
    rows = list(rows)
    in_file = {row.code.casefold(): row for row in rows if row.code}
    parents = {
        code: row.manager_code and row.manager_code.casefold()
        for code, row in in_file.items()
    }
    for row in rows:
        if row.manager_code is None:
            continue
        code = row.manager_code.casefold()
        row.manager_id = employees.get(code)
        if row.manager_id is None and code not in in_file:
            row.refuse("manager", "No employee has this code")
        elif row.manager_id is None and any(
            leads_to(parents[start], start, parents) for start in _above(code, parents)
        ):
            row.refuse("manager", "These managers report to each other")
    is_changed = True
    while is_changed:
        is_changed = False
        for row in rows:
            if row.manager_code is None or row.manager_id or row.errors:
                continue
            if in_file[row.manager_code.casefold()].errors:
                row.refuse("manager", "The row of the manager has errors")
                is_changed = True


def _above(code: str | None, parents: dict[str, str | None]) -> list[str]:
    found: list[str] = []
    while code in parents and code not in found:
        found.append(code)
        code = parents[code]
    return found


def managers_first(rows: Iterable[CheckedRow]) -> list[CheckedRow]:
    """In an order in which every manager exists before their team."""
    rows = list(rows)
    parents = {
        row.code.casefold(): row.manager_code and row.manager_code.casefold()
        for row in rows
        if row.code
    }

    def depth(row: CheckedRow) -> int:
        above = row.manager_code and row.manager_code.casefold()
        return len(_above(above, parents))

    return sorted(rows, key=depth)
