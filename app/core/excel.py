"""Excel files: written for the browser, and read from an upload."""

import csv
import io
import zipfile
from collections.abc import Iterable, Iterator
from tempfile import SpooledTemporaryFile
from typing import IO

from fastapi.responses import StreamingResponse
from openpyxl import Workbook, load_workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE, Cell
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# Larger files go to disk instead of memory.
SPOOL_BYTES = 5 * 1024 * 1024
CHUNK_BYTES = 64 * 1024
# What Excel accepts in one cell.
MAX_CELL = 32_767


def as_text[C: Cell](cell: C, value: str) -> C:
    """Or a value that starts with "=" would run as a formula."""
    cell.value = ILLEGAL_CHARACTERS_RE.sub("", value)[:MAX_CELL]
    cell.data_type = "s"
    return cell


def build_xlsx(
    title: str, columns: dict[str, int], rows: Iterable[Iterable[object]]
) -> IO[bytes]:
    """`columns` maps each heading to its width. Slow: call it in a thread."""
    book = Workbook(write_only=True)
    sheet = book.create_sheet(title)
    sheet.freeze_panes = "A2"
    for number, width in enumerate(columns.values(), start=1):
        sheet.column_dimensions[get_column_letter(number)].width = width

    def cell(value: object) -> WriteOnlyCell:
        if not isinstance(value, str):
            return WriteOnlyCell(sheet, value)
        return as_text(WriteOnlyCell(sheet), value)

    header = [cell(name) for name in columns]
    for item in header:
        item.font = Font(bold=True)
    sheet.append(header)
    for row in rows:
        sheet.append([cell(value) for value in row])
    # Closed by xlsx_response once it is sent.
    file = SpooledTemporaryFile(max_size=SPOOL_BYTES)  # noqa: SIM115
    book.save(file)
    file.seek(0)
    return file


def xlsx_response(file: IO[bytes], name: str) -> StreamingResponse:
    def chunks() -> Iterator[bytes]:
        with file:
            while chunk := file.read(CHUNK_BYTES):
                yield chunk

    return StreamingResponse(
        chunks(),
        media_type=XLSX,
        headers={"Content-Disposition": f'attachment; filename="{name}.xlsx"'},
    )


class InvalidSheetError(ValueError):
    """Not a table that can be read."""


# A small file can hold far more once it is unpacked.
MAX_UNPACKED_BYTES = 100 * 1024 * 1024


def read_table(
    content: bytes, title: str, max_rows: int
) -> list[tuple[int, list[object]]]:
    """The rows of an .xlsx or .csv file with their numbers, without the empty ones.

    Takes the sheet with this title, or else the first. Stops one row after `max_rows`
    below the headings, so the caller sees that there are too many. Slow: call it in a
    thread.
    """
    if content.startswith(b"PK\x03\x04"):
        source = _xlsx_rows(content, title)
    else:
        source = _csv_rows(content)
    rows = []
    for number, values in enumerate(source, start=1):
        cells = [
            None if isinstance(value, str) and not value.strip() else value
            for value in values
        ]
        while cells and cells[-1] is None:
            cells.pop()
        if cells:
            rows.append((number, cells))
        # Many empty rows would keep it busy as well.
        if len(rows) > max_rows or number > max_rows * 10 + 100:
            break
    if not rows:
        raise InvalidSheetError
    return rows


def _xlsx_rows(content: bytes, title: str) -> Iterator[Iterable[object]]:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            if sum(i.file_size for i in archive.infolist()) > MAX_UNPACKED_BYTES:
                raise InvalidSheetError
        book = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        sheet = book[title] if title in book.sheetnames else book.worksheets[0]
        yield from sheet.iter_rows(values_only=True)
    except InvalidSheetError:
        raise
    # openpyxl raises whatever it stumbles over in a broken file.
    except Exception as exc:
        raise InvalidSheetError from exc


def _csv_rows(content: bytes) -> Iterator[Iterable[object]]:
    try:
        text = content.decode("utf-8-sig")
        if "\x00" in text or text.startswith("%PDF"):
            raise InvalidSheetError
        # Excel writes semicolons in some countries.
        first = text.split("\n", 1)[0]
        delimiter = ";" if first.count(";") > first.count(",") else ","
        yield from csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    except (UnicodeDecodeError, csv.Error) as exc:
        raise InvalidSheetError from exc
