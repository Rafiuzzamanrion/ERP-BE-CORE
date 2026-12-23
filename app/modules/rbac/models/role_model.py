from typing import ClassVar
from uuid import UUID

from sqlalchemy import ForeignKey, ForeignKeyConstraint, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.base_model import Base, enum_type
from app.core.permissions import Scope
from app.core.tenancy import TenantMixin
from app.modules.rbac.constants import PlatformRole


class Permission(Base):
    """A copy of the permissions in code, so that grants can reference them."""

    __tablename__ = "permissions"

    code: Mapped[str] = mapped_column(String(120), unique=True)
    module: Mapped[str] = mapped_column(String(40))
    description: Mapped[str] = mapped_column(String(255))
    scopes: Mapped[list]


class RolePermission(TenantMixin, Base):
    __tablename__ = "role_permissions"
    __table_args__ = (
        UniqueConstraint("role_id", "permission_code"),
        # Foreign key checks ignore RLS. Including the tenant keeps them inside it.
        ForeignKeyConstraint(
            ["tenant_id", "role_id"],
            ["roles.tenant_id", "roles.id"],
            ondelete="CASCADE",
        ),
    )

    role_id: Mapped[UUID]
    permission_code: Mapped[str] = mapped_column(
        ForeignKey("permissions.code", ondelete="RESTRICT")
    )
    scope: Mapped[Scope] = mapped_column(enum_type(Scope, "scope"))


class Role(TenantMixin, Base):
    __tablename__ = "roles"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code"),
        # Target of the composite foreign keys.
        UniqueConstraint("tenant_id", "id"),
    )

    code: Mapped[str] = mapped_column(String(140))
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(String(255), default="")
    module: Mapped[str | None] = mapped_column(String(40))
    is_system: Mapped[bool] = mapped_column(default=False)
    requires_two_factor: Mapped[bool] = mapped_column(default=False)

    # Not a column. The service fills it in when it reads roles.
    member_count: ClassVar[int] = 0

    grants: Mapped[list[RolePermission]] = relationship(
        lazy="selectin",
        cascade="all, delete-orphan",
        primaryjoin="Role.id == foreign(RolePermission.role_id)",
        order_by=RolePermission.permission_code,
    )

    @property
    def permissions(self) -> dict[str, Scope]:
        return {grant.permission_code: grant.scope for grant in self.grants}


class MembershipRole(TenantMixin, Base):
    __tablename__ = "membership_roles"
    __table_args__ = (
        UniqueConstraint("membership_id", "role_id"),
        ForeignKeyConstraint(
            ["tenant_id", "role_id"],
            ["roles.tenant_id", "roles.id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "membership_id"],
            ["memberships.tenant_id", "memberships.id"],
            ondelete="CASCADE",
        ),
    )

    membership_id: Mapped[UUID]
    role_id: Mapped[UUID] = mapped_column(index=True)


class PlatformStaff(Base):
    """Our own staff. They are not members of the tenants they look after."""

    __tablename__ = "platform_staff"

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), unique=True
    )
    role: Mapped[PlatformRole] = mapped_column(enum_type(PlatformRole, "role"))
