from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from app.core.base_repository import BaseRepository
from app.core.permissions import PermissionDef
from app.core.tenancy import current_tenant_id
from app.modules.rbac.models.role_model import (
    MembershipRole,
    Permission,
    PlatformStaff,
    Role,
    RolePermission,
)


class PermissionRepository(BaseRepository[Permission]):
    model = Permission

    async def sync(self, permissions: Iterable[PermissionDef]) -> None:
        for permission in permissions:
            values = {
                "module": permission.module,
                "description": permission.description,
                "scopes": list(permission.scopes),
            }
            await self.session.execute(
                insert(Permission)
                .values(code=permission.code, **values)
                .on_conflict_do_update(index_elements=["code"], set_=values)
            )


class RoleRepository(BaseRepository[Role]):
    model = Role

    async def list_all(self) -> list[Role]:
        return await self.all(self.query().order_by(Role.is_system.desc(), Role.name))

    async def get_by_code(self, code: str) -> Role | None:
        return await self.session.scalar(self.query().where(Role.code == code))

    async def is_name_used(self, name: str) -> bool:
        statement = self.query().where(func.lower(Role.name) == name.lower()).limit(1)
        return await self.session.scalar(statement) is not None

    async def get_many(self, role_ids: Iterable[UUID]) -> list[Role]:
        return await self.all(self.query().where(Role.id.in_(list(role_ids))))


class MembershipRoleRepository(BaseRepository[MembershipRole]):
    model = MembershipRole

    async def list_for(self, membership_id: UUID) -> list[MembershipRole]:
        return await self.all(
            self.query().where(MembershipRole.membership_id == membership_id)
        )

    async def roles_for(
        self, membership_ids: Iterable[UUID]
    ) -> list[tuple[UUID, Role]]:
        rows = await self.session.execute(
            select(MembershipRole.membership_id, Role)
            .join(Role, Role.id == MembershipRole.role_id)
            .where(
                MembershipRole.tenant_id == current_tenant_id(self.session),
                MembershipRole.membership_id.in_(list(membership_ids)),
            )
            .order_by(Role.name)
        )
        return [(membership_id, role) for membership_id, role in rows]

    async def is_role_used(self, role_id: UUID) -> bool:
        statement = self.query().where(MembershipRole.role_id == role_id).limit(1)
        return await self.session.scalar(statement) is not None

    async def holders_of(self, permission_code: str) -> set[UUID]:
        """Memberships that hold a permission through any of their roles."""
        return set(
            await self.session.scalars(
                select(MembershipRole.membership_id)
                .join(RolePermission, RolePermission.role_id == MembershipRole.role_id)
                .where(
                    MembershipRole.tenant_id == current_tenant_id(self.session),
                    RolePermission.permission_code == permission_code,
                )
            )
        )


class PlatformStaffRepository(BaseRepository[PlatformStaff]):
    model = PlatformStaff

    async def get_by_user(self, user_id: UUID) -> PlatformStaff | None:
        return await self.session.scalar(
            self.query().where(PlatformStaff.user_id == user_id)
        )
