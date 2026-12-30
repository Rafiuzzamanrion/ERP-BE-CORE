"""CSV files that open correctly in Excel."""

import csv
import io
import re
from collections.abc import Iterable

from fastapi.responses import Response

# Excel runs a cell that starts with one of these. A phone number is only a number.
_FORMULA = re.compile(r"[=+\-@\t\r](?!\d+$)")


def _cell(value: object) -> object:
    if isinstance(value, str) and _FORMULA.match(value):
        return f"'{value}"
    return value


def build_csv(header: list[str], rows: Iterable[Iterable[object]]) -> bytes:
    file = io.StringIO(newline="")
    writer = csv.writer(file)
    writer.writerow(header)
    writer.writerows([_cell(value) for value in row] for row in rows)
    # The mark at the start tells Excel that this is UTF-8, such as Bangla names.
    return file.getvalue().encode("utf-8-sig")


def csv_response(content: bytes, name: str) -> Response:
    return Response(
        content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}.csv"'},
    )
