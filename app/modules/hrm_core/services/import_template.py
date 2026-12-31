"""The Excel file that companies fill in."""

from collections.abc import Sequence
from dataclasses import dataclass
from tempfile import SpooledTemporaryFile
from typing import IO

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from app.core.excel import SPOOL_BYTES, as_text
from app.modules.hrm_core.services.import_columns import Column, Kind

SHEET = "Employees"
BOLD = Font(bold=True)
# The lists of the form are there for this many rows.
LIST_ROWS = 2001
READ_ME = (
    "How to import employees",
    "",
    "1. Fill in the sheet Employees, one row per employee. Do not change the headings.",
    "2. Columns with a star are required. Point at a heading to see a note.",
    "3. Branches, departments, designations, grades and cost centres must exist "
    "already. The sheet Codes lists them.",
    "4. Dates: 2026-01-31 or 31/01/2026.",
    "5. A manager is an employee code: of somebody in the company, or of another row.",
    "6. Leave the employee code empty to get the next free one.",
    "7. Upload the file. Nothing is saved until you have seen the check and start the "
    "import.",
    "",
    "The import only adds new employees. It does not change existing ones.",
)


@dataclass(frozen=True)
class Codes:
    """What can be chosen, with a name beside each code that needs one."""

    rows: Sequence[tuple[str, str]]


def build_template(columns: Sequence[Column], codes: dict[str, Codes]) -> IO[bytes]:
    """`codes` by the key of the column. Slow: call it in a thread."""
    book = Workbook()
    sheet = book.active
    sheet.title = SHEET
    sheet.freeze_panes = "A2"
    lists = book.create_sheet("Codes")
    lists.freeze_panes = "A2"
    for number, column in enumerate(columns, start=1):
        letter = get_column_letter(number)
        cell = as_text(sheet.cell(1, number), column.heading)
        cell.font = BOLD
        if column.note:
            cell.comment = Comment(column.note, "ERP-SoftQare")
        size = sheet.column_dimensions[letter]
        size.width = max(14, len(column.heading) + 2)
        if column.kind is Kind.TEXT:
            # So Excel keeps the first zero, and every digit of a long number.
            size.number_format = "@"
        choices = _choices(column, codes)
        if choices:
            source = _write_list(lists, column.label, choices)
            rule = DataValidation(
                type="list", formula1=f"={source}", allow_blank=not column.required
            )
            rule.add(f"{letter}2:{letter}{LIST_ROWS}")
            sheet.add_data_validation(rule)
    notes = book.create_sheet("Read me")
    notes.column_dimensions["A"].width = 100
    for number, line in enumerate(READ_ME, start=1):
        as_text(notes.cell(number, 1), line)
    notes["A1"].font = BOLD
    file = SpooledTemporaryFile(max_size=SPOOL_BYTES)  # noqa: SIM115
    book.save(file)
    file.seek(0)
    return file


def _choices(column: Column, codes: dict[str, Codes]) -> Sequence[tuple[str, str]]:
    if column.kind is Kind.REF:
        return codes[column.key].rows if column.key in codes else ()
    if column.kind is Kind.YES_NO:
        return (("Yes", ""), ("No", ""))
    if column.key.startswith("custom."):
        return [(choice, "") for choice in column.choices]
    return [
        (text[:1].upper() + text[1:], "")
        for text in (choice.replace("_", " ") for choice in column.choices)
    ]


def _write_list(sheet, label: str, choices: Sequence[tuple[str, str]]) -> str:
    """Next to the other lists. The answer is the address of its codes."""
    is_first = sheet["A1"].value is None
    column = 1 if is_first else sheet.max_column + 1
    has_names = any(name for _, name in choices)
    as_text(sheet.cell(1, column), label).font = BOLD
    if has_names:
        as_text(sheet.cell(1, column + 1), f"{label}: name").font = BOLD
    for row, (code, name) in enumerate(choices, start=2):
        as_text(sheet.cell(row, column), code)
        if has_names:
            as_text(sheet.cell(row, column + 1), name)
    for offset in range(1 + has_names):
        sheet.column_dimensions[get_column_letter(column + offset)].width = 24
    letter = get_column_letter(column)
    return f"Codes!${letter}$2:${letter}${len(choices) + 1}"
