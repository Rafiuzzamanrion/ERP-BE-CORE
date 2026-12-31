from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base_model import Base
from app.core.crypto import EncryptedString
from app.core.tenancy import TenantMixin, tenant_ref
from app.core.timezone import BUSINESS_TIMEZONE
from app.modules.hrm_core.constants import (
    CONFIRMATION_REMINDER_DAYS,
    CONTRACT_REMINDER_DAYS,
    DEFAULT_PROBATION_EXTENSION_MONTHS,
    DEFAULT_PROBATION_MONTHS,
)


class _OrgUnit(TenantMixin):
    """Archived instead of deleted, so that job history can always show it."""

    archived_at: Mapped[datetime | None]


class LegalEntity(_OrgUnit, Base):
    """A company of the tenant, with its own tax numbers."""

    __tablename__ = "legal_entities"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "name"),
        Index(
            "uq_legal_entities_default",
            "tenant_id",
            unique=True,
            postgresql_where="is_default",
        ),
    )

    name: Mapped[str] = mapped_column(String(120))
    short_name: Mapped[str | None] = mapped_column(String(40))
    tin: Mapped[str | None] = mapped_column(EncryptedString)
    bin: Mapped[str | None] = mapped_column(EncryptedString)
    address: Mapped[dict | None]
    logo_url: Mapped[str | None] = mapped_column(String(500))
    logo_public_id: Mapped[str | None] = mapped_column(String(255))
    is_default: Mapped[bool] = mapped_column(default=False)


class Branch(_OrgUnit, Base):
    __tablename__ = "branches"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "code"),
        tenant_ref("legal_entity_id", "legal_entities"),
    )

    legal_entity_id: Mapped[UUID] = mapped_column(index=True)
    name: Mapped[str] = mapped_column(String(120))
    code: Mapped[str] = mapped_column(String(20))
    address: Mapped[dict | None]
    phone: Mapped[str | None] = mapped_column(String(16))
    timezone: Mapped[str] = mapped_column(String(64), default=BUSINESS_TIMEZONE)


class CostCentre(_OrgUnit, Base):
    __tablename__ = "cost_centres"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "code"),
    )

    name: Mapped[str] = mapped_column(String(120))
    code: Mapped[str] = mapped_column(String(20))


class Department(_OrgUnit, Base):
    __tablename__ = "departments"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "code"),
        tenant_ref("parent_id", "departments"),
        tenant_ref("head_employee_id", "employees"),
        tenant_ref("cost_centre_id", "cost_centres"),
    )

    name: Mapped[str] = mapped_column(String(120))
    code: Mapped[str] = mapped_column(String(20))
    parent_id: Mapped[UUID | None] = mapped_column(index=True)
    head_employee_id: Mapped[UUID | None]
    cost_centre_id: Mapped[UUID | None]


class Grade(_OrgUnit, Base):
    __tablename__ = "grades"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "code"),
    )

    name: Mapped[str] = mapped_column(String(120))
    code: Mapped[str] = mapped_column(String(20))
    # Higher is more senior.
    rank: Mapped[int]
    # In poisha per month. A guide for HR, not anybody's salary.
    salary_min: Mapped[int | None] = mapped_column(BigInteger)
    salary_max: Mapped[int | None] = mapped_column(BigInteger)


class Designation(_OrgUnit, Base):
    """A job title. `name` everywhere, so that all six kinds work the same."""

    __tablename__ = "designations"
    __table_args__ = (
        UniqueConstraint("tenant_id", "id"),
        UniqueConstraint("tenant_id", "title"),
        tenant_ref("grade_id", "grades"),
    )

    name: Mapped[str] = mapped_column("title", String(120))
    # What a new job row starts with.
    grade_id: Mapped[UUID | None]


type OrgUnit = LegalEntity | Branch | CostCentre | Department | Grade | Designation


class HrmSettings(TenantMixin, Base):
    """One row per company. Also the lock for whatever must happen one at a time."""

    __tablename__ = "hrm_settings"
    __table_args__ = (UniqueConstraint("tenant_id"),)

    employee_code_pattern: Mapped[str] = mapped_column(String(32))
    # Only ever goes up, so a code is never used twice.
    next_employee_number: Mapped[int] = mapped_column(default=1)
    email_document_reminders: Mapped[bool] = mapped_column(default=False)
    probation_months: Mapped[int] = mapped_column(default=DEFAULT_PROBATION_MONTHS)
    # How much longer probation can last after those months.
    probation_extension_months: Mapped[int] = mapped_column(
        default=DEFAULT_PROBATION_EXTENSION_MONTHS
    )
    confirmation_reminder_days: Mapped[list] = mapped_column(
        default=lambda: list(CONFIRMATION_REMINDER_DAYS)
    )
    contract_reminder_days: Mapped[list] = mapped_column(
        default=lambda: list(CONTRACT_REMINDER_DAYS)
    )
