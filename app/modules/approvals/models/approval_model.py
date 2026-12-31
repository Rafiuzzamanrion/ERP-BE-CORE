from datetime import date, datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.base_model import Base, enum_type
from app.core.tenancy import TenantMixin, tenant_ref
from app.modules.approvals.constants import (
    DEFAULT_ESCALATION_HOURS,
    DEFAULT_REMINDER_HOURS,
    ApproverKind,
    EscalateTo,
    RequestStatus,
    StepMode,
    TaskStatus,
)


def _user() -> ForeignKey:
    return ForeignKey("users.id", ondelete="RESTRICT")


class ApprovalSettings(TenantMixin, Base):
    """One row per company. Also the lock for changes to workflows and delegations."""

    __tablename__ = "approval_settings"
    __table_args__ = (UniqueConstraint("tenant_id"),)

    reminder_hours: Mapped[int] = mapped_column(default=DEFAULT_REMINDER_HOURS)
    escalation_hours: Mapped[int] = mapped_column(default=DEFAULT_ESCALATION_HOURS)
    email_notifications: Mapped[bool] = mapped_column(default=False)


class WorkflowStep(TenantMixin, Base):
    __tablename__ = "approval_workflow_steps"
    __table_args__ = (
        UniqueConstraint("workflow_id", "position"),
        tenant_ref("workflow_id", "approval_workflows", "CASCADE"),
    )

    workflow_id: Mapped[UUID]
    position: Mapped[int]
    approver_kind: Mapped[ApproverKind] = mapped_column(
        enum_type(ApproverKind, "approver_kind")
    )
    # 1 is the direct manager. Only for line managers.
    line_level: Mapped[int | None]
    # A role or an account. No foreign key: when it is gone, the step has nobody and
    # goes to whoever comes next.
    approver_ref: Mapped[UUID | None]
    mode: Mapped[StepMode] = mapped_column(enum_type(StepMode, "mode"))
    # Empty means the hours of the company.
    escalate_after_hours: Mapped[int | None]
    escalate_to: Mapped[EscalateTo | None] = mapped_column(
        enum_type(EscalateTo, "escalate_to")
    )
    escalate_to_ref: Mapped[UUID | None]


class ApprovalWorkflow(TenantMixin, Base):
    """Who approves one type of subject. Deactivated instead of deleted."""

    __tablename__ = "approval_workflows"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "subject_type", "name"),
        Index(
            "uq_approval_workflows_default",
            "tenant_id",
            "subject_type",
            unique=True,
            postgresql_where="is_default",
        ),
        CheckConstraint("active OR NOT is_default", name="default_is_active"),
    )

    subject_type: Mapped[str] = mapped_column(String(80))
    name: Mapped[str] = mapped_column(String(120))
    active: Mapped[bool] = mapped_column(default=True)
    # The highest is tried first.
    priority: Mapped[int] = mapped_column(default=0)
    conditions: Mapped[dict]
    is_default: Mapped[bool] = mapped_column(default=False)

    steps: Mapped[list[WorkflowStep]] = relationship(
        lazy="selectin",
        cascade="all, delete-orphan",
        primaryjoin="ApprovalWorkflow.id == foreign(WorkflowStep.workflow_id)",
        order_by=WorkflowStep.position,
    )


class ApprovalTask(TenantMixin, Base):
    """What waits for one person."""

    __tablename__ = "approval_tasks"
    __table_args__ = (
        tenant_ref("request_id", "approval_requests", "CASCADE"),
        Index(
            "ix_approval_tasks_open",
            "approver_user_id",
            postgresql_where="status = 'open'",
        ),
    )

    request_id: Mapped[UUID] = mapped_column(index=True)
    position: Mapped[int]
    approver_user_id: Mapped[UUID] = mapped_column(_user())
    # Who would have decided, when this is a delegate.
    on_behalf_of_user_id: Mapped[UUID | None] = mapped_column(_user())
    status: Mapped[TaskStatus] = mapped_column(
        enum_type(TaskStatus, "status"), default=TaskStatus.OPEN
    )
    comment: Mapped[str] = mapped_column(String(500), default="")
    decided_at: Mapped[datetime | None]
    reminded_at: Mapped[datetime | None]
    # Set when it went to somebody else, and on what those people got. Once is enough.
    escalated_at: Mapped[datetime | None]


class ApprovalRequest(TenantMixin, Base):
    __tablename__ = "approval_requests"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        tenant_ref("workflow_id", "approval_workflows"),
        Index(
            "uq_approval_requests_pending",
            "tenant_id",
            "subject_type",
            "subject_id",
            unique=True,
            postgresql_where="status = 'pending'",
        ),
    )

    subject_type: Mapped[str] = mapped_column(String(80))
    subject_id: Mapped[UUID] = mapped_column(index=True)
    requested_by: Mapped[UUID] = mapped_column(_user(), index=True)
    # For lists. Never a personal number.
    summary: Mapped[str] = mapped_column(String(255))
    context: Mapped[dict]
    # Whom it is about. They cannot decide either.
    about_user_id: Mapped[UUID | None] = mapped_column(_user())
    workflow_id: Mapped[UUID]
    # The steps as they were when it was submitted, with the people found then.
    steps: Mapped[list]
    status: Mapped[RequestStatus] = mapped_column(
        enum_type(RequestStatus, "status"), default=RequestStatus.PENDING
    )
    current_position: Mapped[int] = mapped_column(default=1)
    decided_at: Mapped[datetime | None]


class ApprovalDelegation(TenantMixin, Base):
    """Somebody else approves for a person on these days."""

    __tablename__ = "approval_delegations"
    __table_args__ = (
        CheckConstraint("ends_on >= starts_on", name="dates"),
        CheckConstraint("delegate_user_id <> user_id", name="delegate"),
    )

    user_id: Mapped[UUID] = mapped_column(_user(), index=True)
    delegate_user_id: Mapped[UUID] = mapped_column(_user(), index=True)
    starts_on: Mapped[date]
    ends_on: Mapped[date]
    # Empty means all of them.
    subject_types: Mapped[list]
    reason: Mapped[str] = mapped_column(String(255), default="")
