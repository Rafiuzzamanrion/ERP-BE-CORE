from datetime import date, datetime
from uuid import UUID

from sqlalchemy import BigInteger, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base_model import Base
from app.core.crypto import EncryptedString
from app.core.tenancy import TenantMixin
from app.modules.hrm_core.models.columns import tenant_ref


class DocumentType(TenantMixin, Base):
    __tablename__ = "hrm_document_types"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "name"),
    )

    name: Mapped[str] = mapped_column(String(120))
    requires_number: Mapped[bool] = mapped_column(default=False)
    requires_expiry: Mapped[bool] = mapped_column(default=False)
    # Days before the expiry date, the largest first.
    reminder_days: Mapped[list]
    archived_at: Mapped[datetime | None]


class EmployeeDocument(TenantMixin, Base):
    """One version of a document. The file itself is in the private bucket."""

    __tablename__ = "employee_documents"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("series_id", "version"),
        Index("ix_employee_documents_expiry", "tenant_id", "expires_on"),
        tenant_ref("employee_id", "employees"),
        tenant_ref("document_type_id", "hrm_document_types"),
    )

    employee_id: Mapped[UUID] = mapped_column(index=True)
    document_type_id: Mapped[UUID]
    # The same for every version of one document.
    series_id: Mapped[UUID]
    version: Mapped[int] = mapped_column(default=1)
    # When a newer version took its place.
    replaced_at: Mapped[datetime | None]
    archived_at: Mapped[datetime | None]
    title: Mapped[str] = mapped_column(String(160))
    number: Mapped[str | None] = mapped_column(EncryptedString)
    issued_on: Mapped[date | None]
    expires_on: Mapped[date | None]
    storage_key: Mapped[str] = mapped_column(String(255), unique=True)
    file_name: Mapped[str] = mapped_column(String(120))
    content_type: Mapped[str] = mapped_column(String(100))
    size: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    uploaded_by: Mapped[UUID | None]


class DocumentReminder(TenantMixin, Base):
    """Marks a reminder as sent, so that nobody gets it twice."""

    __tablename__ = "employee_document_reminders"
    __table_args__ = (
        UniqueConstraint("document_id", "reminder_day"),
        tenant_ref("document_id", "employee_documents", "CASCADE"),
    )

    document_id: Mapped[UUID]
    reminder_day: Mapped[int]
