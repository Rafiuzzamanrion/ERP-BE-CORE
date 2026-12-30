from datetime import date, datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base_model import Base, enum_type
from app.core.crypto import EncryptedString
from app.core.tenancy import TenantMixin
from app.modules.hrm_core.constants import (
    BloodGroup,
    CustomFieldType,
    EmployeeStatus,
    EmploymentType,
    FestivalGroup,
    Gender,
    JobReason,
    MaritalStatus,
)
from app.modules.hrm_core.models.columns import tenant_ref


class Employee(TenantMixin, Base):
    """A person who works for the tenant. What they work as is in the job history."""

    __tablename__ = "employees"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "employee_code"),
        UniqueConstraint("tenant_id", "user_id"),
        Index("ix_employees_nid_index", "tenant_id", "nid_index"),
        Index("ix_employees_passport_index", "tenant_id", "passport_index"),
    )

    employee_code: Mapped[str] = mapped_column(String(40))
    # The account, once the person has one.
    user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    first_name: Mapped[str] = mapped_column(String(120))
    # Many people have one name only.
    last_name: Mapped[str] = mapped_column(String(120), default="")
    name_bn: Mapped[str | None] = mapped_column(String(240))
    photo_url: Mapped[str | None] = mapped_column(String(500))
    photo_public_id: Mapped[str | None] = mapped_column(String(255))
    work_email: Mapped[str | None] = mapped_column(String(254))
    personal_email: Mapped[str | None] = mapped_column(String(254))
    phone: Mapped[str | None] = mapped_column(String(16))
    alternate_phone: Mapped[str | None] = mapped_column(String(16))
    date_of_birth: Mapped[date | None]
    gender: Mapped[Gender | None] = mapped_column(enum_type(Gender, "gender"))
    marital_status: Mapped[MaritalStatus | None] = mapped_column(
        enum_type(MaritalStatus, "marital_status")
    )
    blood_group: Mapped[BloodGroup | None] = mapped_column(
        enum_type(BloodGroup, "blood_group")
    )
    festival_group: Mapped[FestivalGroup | None] = mapped_column(
        enum_type(FestivalGroup, "festival_group")
    )
    nid: Mapped[str | None] = mapped_column(EncryptedString)
    nid_index: Mapped[str | None] = mapped_column(String(64))
    tin: Mapped[str | None] = mapped_column(EncryptedString)
    passport_number: Mapped[str | None] = mapped_column(EncryptedString)
    passport_index: Mapped[str | None] = mapped_column(String(64))
    present_address: Mapped[dict | None]
    permanent_address: Mapped[dict | None]
    join_date: Mapped[date]
    status: Mapped[EmployeeStatus] = mapped_column(enum_type(EmployeeStatus, "status"))
    contract_end_date: Mapped[date | None]
    custom: Mapped[dict]

    @property
    def name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()


class EmployeeJob(TenantMixin, Base):
    """What somebody works as during some days. See services/job_history_rules.py."""

    __tablename__ = "employee_job_history"
    __table_args__ = (
        UniqueConstraint("employee_id", "effective_from"),
        Index(
            "uq_employee_job_history_open",
            "employee_id",
            unique=True,
            postgresql_where="effective_to IS NULL",
        ),
        CheckConstraint("effective_to >= effective_from", name="dates"),
        CheckConstraint("manager_employee_id <> employee_id", name="manager"),
        tenant_ref("employee_id", "employees", "CASCADE"),
        tenant_ref("manager_employee_id", "employees"),
        tenant_ref("legal_entity_id", "legal_entities"),
        tenant_ref("branch_id", "branches"),
        tenant_ref("department_id", "departments"),
        tenant_ref("designation_id", "designations"),
        tenant_ref("grade_id", "grades"),
        tenant_ref("cost_centre_id", "cost_centres"),
    )

    employee_id: Mapped[UUID]
    effective_from: Mapped[date]
    # The last day. Empty means until further notice.
    effective_to: Mapped[date | None]
    legal_entity_id: Mapped[UUID]
    branch_id: Mapped[UUID] = mapped_column(index=True)
    department_id: Mapped[UUID] = mapped_column(index=True)
    designation_id: Mapped[UUID] = mapped_column(index=True)
    grade_id: Mapped[UUID | None]
    cost_centre_id: Mapped[UUID | None]
    manager_employee_id: Mapped[UUID | None] = mapped_column(index=True)
    employment_type: Mapped[EmploymentType] = mapped_column(
        enum_type(EmploymentType, "employment_type")
    )
    reason: Mapped[JobReason] = mapped_column(enum_type(JobReason, "reason"))
    note: Mapped[str] = mapped_column(String(500), default="")
    created_by: Mapped[UUID | None]


class EmergencyContact(TenantMixin, Base):
    __tablename__ = "employee_emergency_contacts"
    __table_args__ = (tenant_ref("employee_id", "employees", "CASCADE"),)

    employee_id: Mapped[UUID] = mapped_column(index=True)
    name: Mapped[str] = mapped_column(String(120))
    relation: Mapped[str] = mapped_column(String(60))
    phone: Mapped[str] = mapped_column(String(16))
    address: Mapped[str | None] = mapped_column(String(500))


class CustomField(TenantMixin, Base):
    """A field that the company added. The values are in `employees.custom`."""

    __tablename__ = "hrm_custom_fields"
    __table_args__ = (UniqueConstraint("tenant_id", "entity", "key"),)

    entity: Mapped[str] = mapped_column(String(40), default="employee")
    # Never changes, and neither does the type: values are stored under them.
    key: Mapped[str] = mapped_column(String(60))
    label: Mapped[str] = mapped_column(String(120))
    type: Mapped[CustomFieldType] = mapped_column(enum_type(CustomFieldType, "type"))
    options: Mapped[list]
    required: Mapped[bool] = mapped_column(default=False)
    section: Mapped[str] = mapped_column(String(120), default="")
    sort: Mapped[int] = mapped_column(default=0)
    archived_at: Mapped[datetime | None]
