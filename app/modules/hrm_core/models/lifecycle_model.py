from datetime import date, datetime
from uuid import UUID

from sqlalchemy import Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base_model import Base, enum_type
from app.core.tenancy import TenantMixin, tenant_ref
from app.modules.hrm_core.constants import DueKind, LifecycleStatus, LifecycleType


class LifecycleAction(TenantMixin, Base):
    """A change to somebody's job that needs approval and has its own day."""

    __tablename__ = "hrm_lifecycle_actions"
    __table_args__ = (
        tenant_ref("employee_id", "employees", "CASCADE"),
        tenant_ref("document_id", "employee_documents"),
        Index(
            "uq_hrm_lifecycle_actions_open",
            "employee_id",
            "type",
            unique=True,
            postgresql_where="status IN ('draft', 'pending_approval', 'approved')",
        ),
        Index("ix_hrm_lifecycle_actions_due", "status", "effective_from"),
    )

    employee_id: Mapped[UUID] = mapped_column(index=True)
    type: Mapped[LifecycleType] = mapped_column(enum_type(LifecycleType, "type"))
    effective_from: Mapped[date]
    # The new values, and those they take the place of. Ids and dates as text.
    changes: Mapped[dict]
    previous: Mapped[dict]
    reason: Mapped[str] = mapped_column(String(255))
    note: Mapped[str] = mapped_column(String(500), default="")
    document_id: Mapped[UUID | None]
    status: Mapped[LifecycleStatus] = mapped_column(
        enum_type(LifecycleStatus, "status"), default=LifecycleStatus.DRAFT
    )
    approval_request_id: Mapped[UUID | None]
    # No foreign key: a planned row of the job history can still be cancelled.
    applied_job_history_id: Mapped[UUID | None]
    applied_at: Mapped[datetime | None]
    # The code of the error, when its day came and it could not be applied.
    problem: Mapped[str | None] = mapped_column(String(60))
    created_by: Mapped[UUID | None]


class LifecycleReminder(TenantMixin, Base):
    """Marks a reminder as sent, so that nobody gets it twice."""

    __tablename__ = "hrm_lifecycle_reminders"
    __table_args__ = (
        UniqueConstraint("employee_id", "kind", "due_on", "reminder_day"),
        tenant_ref("employee_id", "employees", "CASCADE"),
    )

    employee_id: Mapped[UUID]
    kind: Mapped[DueKind] = mapped_column(enum_type(DueKind, "kind"))
    # A new date gets new reminders.
    due_on: Mapped[date]
    reminder_day: Mapped[int]
