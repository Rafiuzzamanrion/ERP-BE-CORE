from datetime import datetime
from uuid import UUID

from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.base_model import Base, enum_type
from app.core.tenancy import TenantMixin
from app.core.timezone import BUSINESS_TIMEZONE
from app.modules.users.constants import MembershipStatus


class User(Base):
    """A person. Global: the same account can belong to several tenants."""

    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(254), unique=True)
    phone: Mapped[str | None] = mapped_column(String(16), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    # Empty until an invited person chooses one.
    password_hash: Mapped[str | None] = mapped_column(String(72))
    email_verified_at: Mapped[datetime | None]
    is_active: Mapped[bool] = mapped_column(default=True)
    # Raising it makes every access token of this user invalid at once.
    token_version: Mapped[int] = mapped_column(default=0)
    timezone: Mapped[str] = mapped_column(String(64), default=BUSINESS_TIMEZONE)
    locale: Mapped[str] = mapped_column(String(8), default="en")
    last_login_at: Mapped[datetime | None]
    avatar_url: Mapped[str | None] = mapped_column(String(500))
    avatar_public_id: Mapped[str | None] = mapped_column(String(255))


class Membership(TenantMixin, Base):
    """A user inside one tenant."""

    __tablename__ = "memberships"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id"),
        # Target of the composite foreign key from membership_roles.
        UniqueConstraint("tenant_id", "id"),
    )

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    # The name this tenant uses. The global name belongs to the person.
    display_name: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[MembershipStatus] = mapped_column(
        enum_type(MembershipStatus, "status")
    )
    invited_by: Mapped[UUID | None]
    # When the newest invitation was sent.
    invited_at: Mapped[datetime | None]
    joined_at: Mapped[datetime | None]
    deactivated_at: Mapped[datetime | None]

    user: Mapped[User] = relationship(lazy="joined", innerjoin=True)
