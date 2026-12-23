"""Excel files, streamed to the browser."""

from collections.abc import Iterable, Iterator
from tempfile import SpooledTemporaryFile
from typing import IO

from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# Larger files go to disk instead of memory.
SPOOL_BYTES = 5 * 1024 * 1024
CHUNK_BYTES = 64 * 1024
# What Excel accepts in one cell.
MAX_CELL = 32_767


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
        text = WriteOnlyCell(sheet, ILLEGAL_CHARACTERS_RE.sub("", value)[:MAX_CELL])
        # Or a value that starts with "=" would run as a formula.
        text.data_type = "s"
        return text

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
