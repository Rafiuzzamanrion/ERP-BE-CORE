from datetime import datetime
from typing import Literal
from uuid import UUID

from app.core.pagination import ListQuery
from app.core.types import PublicModel
from app.modules.hrm_core.constants import ImportStatus


class ImportPublic(PublicModel):
    id: UUID
    file_name: str
    status: ImportStatus
    total_rows: int
    valid_rows: int
    error_rows: int
    warning_rows: int
    checked_at: datetime | None
    problem: str | None
    has_file: bool
    can_start: bool
    created_at: datetime
    created_by: str | None
    finished_at: datetime | None


class ImportRowsQuery(ListQuery):
    level: Literal["error", "warning"] | None = None


class ImportMessage(PublicModel):
    level: Literal["error", "warning"]
    column: str
    message: str


class ImportRow(PublicModel):
    row: int
    employee_code: str | None
    messages: list[ImportMessage]
