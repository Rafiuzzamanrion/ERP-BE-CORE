from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base_model import Base, enum_type
from app.core.timezone import BUSINESS_TIMEZONE
from app.modules.tenants.constants import ModuleStatus, SubscriptionStatus, TenantStatus

# These are platform tables: they describe tenants, so RLS does not apply (ADR-004).


class Tenant(Base):
    __tablename__ = "tenants"

    name: Mapped[str] = mapped_column(String(120))
    slug: Mapped[str] = mapped_column(String(140), unique=True)
    status: Mapped[TenantStatus] = mapped_column(
        enum_type(TenantStatus, "status"), default=TenantStatus.ACTIVE
    )
    suspended_at: Mapped[datetime | None]
    suspension_reason: Mapped[str | None] = mapped_column(String(255))
    timezone: Mapped[str] = mapped_column(String(64), default=BUSINESS_TIMEZONE)
    currency: Mapped[str] = mapped_column(String(3), default="BDT")
    locale: Mapped[str] = mapped_column(String(8), default="en")
    logo_url: Mapped[str | None] = mapped_column(String(500))
    logo_public_id: Mapped[str | None] = mapped_column(String(255))


class Plan(Base):
    __tablename__ = "plans"

    code: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    # In poisha per month. Empty until the owner decides the prices.
    price_minor: Mapped[int | None] = mapped_column(BigInteger)
    currency: Mapped[str] = mapped_column(String(3), default="BDT")
    period_days: Mapped[int]
    module_codes: Mapped[list]
    # Active and invited people. Empty means no limit.
    max_users: Mapped[int | None]
    is_active: Mapped[bool] = mapped_column(default=True)


class Subscription(Base):
    __tablename__ = "subscriptions"

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="RESTRICT"), unique=True
    )
    plan_id: Mapped[UUID] = mapped_column(ForeignKey("plans.id", ondelete="RESTRICT"))
    status: Mapped[SubscriptionStatus] = mapped_column(
        enum_type(SubscriptionStatus, "status")
    )
    period_start: Mapped[datetime]
    period_end: Mapped[datetime]


class TenantModule(Base):
    __tablename__ = "tenant_modules"
    __table_args__ = (UniqueConstraint("tenant_id", "module_code"),)

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="RESTRICT")
    )
    module_code: Mapped[str] = mapped_column(String(40))
    status: Mapped[ModuleStatus] = mapped_column(enum_type(ModuleStatus, "status"))
    # Empty means no end date.
    valid_until: Mapped[datetime | None]
