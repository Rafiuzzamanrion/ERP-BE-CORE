from datetime import datetime
from uuid import UUID

from sqlalchemy import Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base_model import Base
from app.core.tenancy import TenantMixin


class _Entry:
    """Append-only: the app's database role may insert and read, nothing else."""

    actor_id: Mapped[UUID | None] = mapped_column(index=True)
    action: Mapped[str] = mapped_column(String(80))
    entity_type: Mapped[str] = mapped_column(String(80))
    entity_id: Mapped[UUID | None]
    changes: Mapped[dict]
    ip: Mapped[str | None] = mapped_column(String(45))
    request_id: Mapped[str] = mapped_column(String(64))


class AuditLog(_Entry, TenantMixin, Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_entity", "tenant_id", "entity_type", "entity_id"),
    )


class PlatformAuditLog(_Entry, Base):
    """What platform staff did. `tenant_id` is the tenant it was done to."""

    __tablename__ = "platform_audit_logs"

    tenant_id: Mapped[UUID | None] = mapped_column(index=True)


class BreachLog(Base):
    """Personal data breaches, kept for the regulator (ADR-012). No screen yet."""

    __tablename__ = "breach_logs"

    tenant_id: Mapped[UUID | None]
    detected_at: Mapped[datetime]
    reported_at: Mapped[datetime | None]
    summary: Mapped[str] = mapped_column(Text)
    data_categories: Mapped[list]
    affected_count: Mapped[int | None]
