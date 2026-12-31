from datetime import datetime
from uuid import UUID

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base_model import Base, enum_type
from app.core.tenancy import TenantMixin
from app.modules.hrm_core.constants import ImportStatus


class EmployeeImport(TenantMixin, Base):
    """An uploaded file of employees. It is in the private bucket for some days."""

    __tablename__ = "employee_imports"

    # Empty once the file is deleted.
    storage_key: Mapped[str | None] = mapped_column(String(255), unique=True)
    file_name: Mapped[str] = mapped_column(String(120))
    sha256: Mapped[str] = mapped_column(String(64))
    status: Mapped[ImportStatus] = mapped_column(
        enum_type(ImportStatus, "status"), default=ImportStatus.UPLOADED
    )
    total_rows: Mapped[int] = mapped_column(default=0)
    valid_rows: Mapped[int] = mapped_column(default=0)
    error_rows: Mapped[int] = mapped_column(default=0)
    warning_rows: Mapped[int] = mapped_column(default=0)
    # The rows with messages: row number, employee code and messages. Nothing else
    # about the person.
    result: Mapped[list] = mapped_column(default=list)
    checked_at: Mapped[datetime | None]
    # The code of the error, if the import failed.
    problem: Mapped[str | None] = mapped_column(String(60))
    created_by: Mapped[UUID | None]
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
