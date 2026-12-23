from datetime import datetime
from uuid import UUID

from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base_model import Base
from app.core.tenancy import TenantMixin


class _Message:
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    type: Mapped[str] = mapped_column(String(80))
    title: Mapped[str] = mapped_column(String(255))
    body: Mapped[str] = mapped_column(Text, default="")
    data: Mapped[dict]
    read_at: Mapped[datetime | None]


class Notification(_Message, TenantMixin, Base):
    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_inbox", "tenant_id", "user_id", "id"),)


class PlatformNotification(_Message, Base):
    """For platform staff, who work for no company."""

    __tablename__ = "platform_notifications"
    __table_args__ = (Index("ix_platform_notifications_inbox", "user_id", "id"),)


class EmailTemplate(Base):
    """Seeded once. Edits made by an admin are never overwritten."""

    __tablename__ = "email_templates"

    key: Mapped[str] = mapped_column(String(80), unique=True)
    subject: Mapped[str] = mapped_column(String(255))
    html: Mapped[str] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)
