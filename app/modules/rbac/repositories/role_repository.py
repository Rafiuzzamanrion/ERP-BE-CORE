from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from app.core.base_repository import BaseRepository
from app.core.permissions import PermissionDef
from app.core.tenancy import current_tenant_id
from app.modules.rbac.constants import PlatformRole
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

    async def custom_with(self, codes: Iterable[str]) -> list[Role]:
        return await self.all(
            self.query()
            .where(
                Role.is_system.is_(False),
                Role.grants.any(RolePermission.permission_code.in_(list(codes))),
            )
            .order_by(Role.name)
        )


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

    async def members_with(self, role_id: UUID) -> set[UUID]:
        rows = await self.all(self.query().where(MembershipRole.role_id == role_id))
        return {row.membership_id for row in rows}

    async def count_by_role(self) -> dict[UUID, int]:
        rows = await self.session.execute(
            select(MembershipRole.role_id, func.count())
            .where(MembershipRole.tenant_id == current_tenant_id(self.session))
            .group_by(MembershipRole.role_id)
        )
        return {role_id: number for role_id, number in rows}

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

    async def roles_by_user(
        self, role: PlatformRole | None
    ) -> dict[UUID, PlatformRole]:
        statement = self.query()
        if role:
            statement = statement.where(PlatformStaff.role == role)
        return {staff.user_id: staff.role for staff in await self.all(statement)}

    async def lock_owners(self) -> set[UUID]:
        owners = await self.all(
            self.query()
            .where(PlatformStaff.role == PlatformRole.OWNER)
            .order_by(PlatformStaff.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return {staff.user_id for staff in owners}
