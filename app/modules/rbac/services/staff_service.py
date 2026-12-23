from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import transaction
from app.core.exceptions import ForbiddenError
from app.modules.audit.services.audit_service import AuditService
from app.modules.rbac.constants import PlatformRole
from app.modules.rbac.exceptions import StaffNotFoundError
from app.modules.rbac.repositories.role_repository import PlatformStaffRepository
from app.modules.rbac.schemas.staff_schema import (
    StaffAssign,
    StaffListQuery,
    StaffPublic,
)
from app.modules.rbac.services.rbac_service import RbacService
from app.modules.users.exceptions import OwnAccountError, UserNotFoundError
from app.modules.users.services.user_service import UserService


class StaffService:
    """Who works for the platform, and with which role."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.staff = PlatformStaffRepository(session)
        self.rbac = RbacService(session)
        self.users = UserService(session)
        self.audit = AuditService(session)

    async def list_staff(self, query: StaffListQuery) -> tuple[list[StaffPublic], int]:
        roles = await self.staff.roles_by_user(query.role)
        users, total = await self.users.search_among(set(roles), query.search, query)
        return [self._present(user, roles[user.id]) for user in users], total

    async def assign(self, data: StaffAssign, actor_id: UUID) -> StaffPublic:
        async with transaction(self.session):
            user = await self.users.find_by_email(data.email)
            if user is None:
                raise UserNotFoundError
            await self._check(user.id, actor_id)
            await self.rbac.set_platform_role(user.id, data.role)
        return self._present(user, data.role)

    async def remove(self, user_id: UUID, actor_id: UUID) -> None:
        async with transaction(self.session):
            await self._check(user_id, actor_id)
            staff = await self.staff.get_by_user(user_id)
            if staff is None:
                raise StaffNotFoundError
            await self.staff.delete(staff)
            await self.audit.record_platform(
                "platform.staff.remove", "user", user_id, before={"role": staff.role}
            )

    async def _check(self, user_id: UUID, actor_id: UUID) -> None:
        """Nobody changes their own role, so whoever does this stays an owner.

        The lock keeps two owners from removing each other at the same moment.
        """
        if user_id == actor_id:
            raise OwnAccountError
        if actor_id not in await self.staff.lock_owners():
            raise ForbiddenError

    @staticmethod
    def _present(user, role: PlatformRole) -> StaffPublic:
        return StaffPublic(
            id=user.id, user_id=user.id, name=user.name, email=user.email, role=role
        )
