from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import get_context
from app.core.database import transaction
from app.core.events import publish_event
from app.core.permissions import Scope
from app.core.tenancy import current_tenant_id, set_identity
from app.core.timezone import utcnow
from app.modules.audit.services.audit_service import AuditService
from app.modules.notifications.services.notification_service import NotificationService
from app.modules.rbac.schemas.role_schema import Access, RoleSummary
from app.modules.rbac.services.rbac_service import RbacService
from app.modules.tenants.constants import TENANT_MANAGE
from app.modules.users.constants import MembershipStatus
from app.modules.users.events import USER_INVITED
from app.modules.users.exceptions import (
    AlreadyMemberError,
    LastOwnerError,
    MembershipStatusError,
    OwnAccountError,
    UserNotFoundError,
)
from app.modules.users.models.user_model import Membership
from app.modules.users.repositories.user_repository import MembershipRepository
from app.modules.users.schemas.user_schema import (
    MemberPublic,
    MembershipUpdate,
    UserInvite,
    UserListQuery,
)
from app.modules.users.services.user_service import UserService


class MembershipService:
    """Users inside the current tenant."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.memberships = MembershipRepository(session)
        self.users = UserService(session)
        self.rbac = RbacService(session)
        self.audit = AuditService(session)
        self.notifications = NotificationService(session)

    # --- Reading -------------------------------------------------------------------

    async def list_of_user(self, user_id: UUID) -> list[Membership]:
        """All tenants of one person, for signing in and switching."""
        await set_identity(self.session, user_id)
        return await self.memberships.list_of_user(user_id)

    async def find_for_user(self, user_id: UUID) -> Membership | None:
        return await self.memberships.get_for_user(user_id)

    async def get(self, membership_id: UUID) -> Membership:
        membership = await self.memberships.get(membership_id)
        if membership is None:
            raise UserNotFoundError
        return membership

    async def get_member(
        self, membership_id: UUID, viewer_id: UUID, scope: Scope
    ) -> MemberPublic:
        membership = await self._get_in_scope(membership_id, viewer_id, scope)
        return (await self._present([membership]))[0]

    async def list_members(
        self, query: UserListQuery, viewer_id: UUID, scope: Scope
    ) -> tuple[list[MemberPublic], int]:
        memberships, total = await self.memberships.list_page(
            query, only_user_id=None if scope is Scope.ALL else viewer_id
        )
        return await self._present(memberships), total

    # --- Joining -------------------------------------------------------------------

    async def add_owner(self, user_id: UUID, role_code: str) -> Membership:
        """The person who registers a tenant is a member straight away."""
        async with transaction(self.session):
            membership = await self.memberships.add(
                Membership(
                    user_id=user_id,
                    status=MembershipStatus.ACTIVE,
                    joined_at=utcnow(),
                )
            )
            await self.rbac.assign_system_role(membership.id, role_code)
        return membership

    async def invite(self, data: UserInvite, actor: Access) -> MemberPublic:
        async with transaction(self.session):
            membership = await self._add_invited(data.email, data.name)
            await self.rbac.set_roles(membership.id, data.role_ids, actor)
            await self._after_invite(membership, data.email)
            return (await self._present([membership]))[0]

    async def invite_with_system_role(
        self, email: str, name: str, role_code: str
    ) -> Membership:
        async with transaction(self.session):
            membership = await self._add_invited(email, name)
            await self.rbac.assign_system_role(membership.id, role_code)
            await self._after_invite(membership, email)
        return membership

    async def resend_invite(self, membership_id: UUID) -> None:
        async with transaction(self.session):
            membership = await self.get(membership_id)
            if membership.status is not MembershipStatus.INVITED:
                raise MembershipStatusError
            await self._after_invite(membership, membership.user.email)

    async def activate_invited(self, user_id: UUID) -> Membership:
        """The person accepted the invitation."""
        async with transaction(self.session):
            membership = await self.memberships.get_for_user(user_id)
            if membership is None or membership.status is not MembershipStatus.INVITED:
                raise MembershipStatusError
            membership.status = MembershipStatus.ACTIVE
            membership.joined_at = utcnow()
            await self.audit.record("users.invite.accept", "user", membership.id)
            if membership.invited_by:
                await self.notifications.notify(
                    membership.invited_by,
                    type="user.joined",
                    title=f"{membership.user.name} accepted your invitation",
                    data={"membership_id": str(membership.id)},
                )
        return membership

    # --- Changing ------------------------------------------------------------------

    async def update(
        self, membership_id: UUID, data: MembershipUpdate, viewer_id: UUID, scope: Scope
    ) -> MemberPublic:
        async with transaction(self.session):
            membership = await self._get_in_scope(membership_id, viewer_id, scope)
            before = {"display_name": membership.display_name}
            membership.display_name = data.display_name
            await self.audit.record(
                "users.user.update",
                "user",
                membership.id,
                before=before,
                after={"display_name": data.display_name},
            )
        return (await self._present([membership]))[0]

    async def set_roles(
        self, membership_id: UUID, role_ids: list[UUID], actor: Access
    ) -> MemberPublic:
        async with transaction(self.session):
            membership = await self.get(membership_id)
            before = await self._role_codes(membership_id)
            owners = await self._lock_owners()
            await self.rbac.set_roles(membership_id, role_ids, actor)
            if membership_id in owners:
                still_owners = await self.rbac.holders_of(TENANT_MANAGE)
                if not owners & still_owners:
                    raise LastOwnerError
            after = await self._role_codes(membership_id)
            await self.audit.record(
                "users.user.set_roles",
                "user",
                membership_id,
                before={"roles": before},
                after={"roles": after},
            )
            if before != after:
                await self.notifications.notify(
                    membership.user_id, type="user.roles", title="Your roles changed"
                )
        return (await self._present([membership]))[0]

    async def deactivate(self, membership_id: UUID, viewer_id: UUID) -> MemberPublic:
        """Block someone's access to this tenant. Reversible, and nothing is deleted."""
        async with transaction(self.session):
            owners = await self._lock_owners()
            membership = await self.get(membership_id)
            if membership.user_id == viewer_id:
                raise OwnAccountError
            if membership.status is MembershipStatus.DEACTIVATED:
                raise MembershipStatusError
            if owners == {membership_id}:
                raise LastOwnerError
            await self._change_status(membership, MembershipStatus.DEACTIVATED)
        return (await self._present([membership]))[0]

    async def reactivate(self, membership_id: UUID) -> MemberPublic:
        async with transaction(self.session):
            membership = await self.get(membership_id)
            if membership.status is not MembershipStatus.DEACTIVATED:
                raise MembershipStatusError
            # Someone who never accepted the invitation still has to.
            status = (
                MembershipStatus.ACTIVE
                if membership.joined_at
                else MembershipStatus.INVITED
            )
            await self._change_status(membership, status)
        return (await self._present([membership]))[0]

    # --- Helpers -------------------------------------------------------------------

    async def _get_in_scope(
        self, membership_id: UUID, viewer_id: UUID, scope: Scope
    ) -> Membership:
        membership = await self.get(membership_id)
        # "team" needs the reporting line, which comes with HRM. Until then it is "own".
        if scope is not Scope.ALL and membership.user_id != viewer_id:
            raise UserNotFoundError
        return membership

    async def _add_invited(self, email: str, name: str) -> Membership:
        user = await self.users.find_by_email(email)
        if user is None:
            user = await self.users.create(email=email, name=name)
        elif await self.memberships.get_for_user(user.id):
            raise AlreadyMemberError
        membership = Membership(
            user_id=user.id,
            user=user,
            display_name=name,
            status=MembershipStatus.INVITED,
            invited_by=get_context().actor_id,
        )
        return await self.memberships.add(membership)

    async def _after_invite(self, membership: Membership, email: str) -> None:
        await self.audit.record(
            "users.user.invite", "user", membership.id, after={"email": email}
        )
        publish_event(
            self.session,
            USER_INVITED,
            {"membership_id": str(membership.id)},
            current_tenant_id(self.session),
        )

    async def _lock_owners(self) -> set[UUID]:
        holders = await self.rbac.holders_of(TENANT_MANAGE)
        return {owner.id for owner in await self.memberships.lock_active(holders)}

    async def _change_status(
        self, membership: Membership, status: MembershipStatus
    ) -> None:
        before = {"status": membership.status}
        membership.status = status
        deactivated = status is MembershipStatus.DEACTIVATED
        membership.deactivated_at = utcnow() if deactivated else None
        await self.audit.record(
            f"users.user.{'deactivate' if deactivated else 'reactivate'}",
            "user",
            membership.id,
            before=before,
            after={"status": status},
        )

    async def _role_codes(self, membership_id: UUID) -> list[str]:
        roles = await self.rbac.roles_of([membership_id])
        return sorted(role.code for role in roles[membership_id])

    async def _present(self, memberships: list[Membership]) -> list[MemberPublic]:
        roles = await self.rbac.roles_of([m.id for m in memberships])
        return [
            MemberPublic(
                id=m.id,
                user_id=m.user_id,
                name=m.display_name or m.user.name,
                email=m.user.email,
                phone=m.user.phone,
                status=m.status,
                joined_at=m.joined_at,
                roles=[RoleSummary.model_validate(role) for role in roles[m.id]],
            )
            for m in memberships
        ]
