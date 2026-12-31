from collections import defaultdict
from collections.abc import Iterable
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import bump_version, cache_get, cache_set, get_version
from app.core.database import on_commit, transaction
from app.core.permissions import Scope, covers, merge_grants
from app.core.tenancy import current_tenant_id
from app.core.text import slugify
from app.modules.audit.services.audit_service import AuditService
from app.modules.rbac.constants import (
    BASIC_ACCESS,
    OWNER_ONLY,
    PERMISSIONS,
    PLATFORM_ROLE_PERMISSIONS,
    ROLE_TEMPLATES,
    PlatformRole,
)
from app.modules.rbac.exceptions import (
    GrantExceedsOwnError,
    OwnerOnlyPermissionError,
    RoleInUseError,
    RoleNameTakenError,
    RoleNotFoundError,
    SystemRoleError,
)
from app.modules.rbac.models.role_model import (
    MembershipRole,
    PlatformStaff,
    Role,
    RolePermission,
)
from app.modules.rbac.repositories.role_repository import (
    MembershipRoleRepository,
    PermissionRepository,
    PlatformStaffRepository,
    RoleRepository,
)
from app.modules.rbac.schemas.role_schema import Access, RoleCreate, RoleUpdate

ACCESS_TTL = 5 * 60


def _version_key(tenant_id: UUID) -> str:
    return f"roles:{tenant_id}"


def _snapshot(role: Role) -> dict:
    return {
        "name": role.name,
        "description": role.description,
        "requires_two_factor": role.requires_two_factor,
        "permissions": role.permissions,
    }


class RbacService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.permissions = PermissionRepository(session)
        self.roles = RoleRepository(session)
        self.assignments = MembershipRoleRepository(session)
        self.staff = PlatformStaffRepository(session)
        self.audit = AuditService(session)

    # --- Access checks -------------------------------------------------------------

    async def get_access(self, membership_id: UUID) -> Access:
        """Cached per member. Any role change in the tenant starts a new version."""
        tenant_id = current_tenant_id(self.session)
        version = await get_version(_version_key(tenant_id))
        key = f"access:{tenant_id}:{membership_id}:{version}"
        if cached := await cache_get(key):
            return Access.model_validate(cached)
        rows = await self.assignments.roles_for([membership_id])
        access = Access(
            permissions=merge_grants(
                [
                    *BASIC_ACCESS.items(),
                    *(g for _, role in rows for g in role.permissions.items()),
                ]
            ),
            requires_two_factor=any(role.requires_two_factor for _, role in rows),
            roles_version=version,
        )
        await cache_set(key, access.model_dump(mode="json"), ACCESS_TTL)
        return access

    async def get_platform_role(self, user_id: UUID) -> PlatformRole | None:
        staff = await self.staff.get_by_user(user_id)
        return staff.role if staff else None

    @staticmethod
    def platform_permissions(role: PlatformRole | None) -> frozenset[str]:
        return PLATFORM_ROLE_PERMISSIONS[role] if role else frozenset()

    async def platform_owner_ids(self) -> set[UUID]:
        return set(await self.staff.roles_by_user(PlatformRole.OWNER))

    async def set_platform_role(self, user_id: UUID, role: PlatformRole) -> None:
        async with transaction(self.session):
            staff = await self.staff.get_by_user(user_id)
            before = {"role": staff.role} if staff else None
            if staff:
                staff.role = role
            else:
                await self.staff.add(PlatformStaff(user_id=user_id, role=role))
            await self.audit.record_platform(
                "platform.staff.set",
                "user",
                user_id,
                before=before,
                after={"role": role},
            )

    # --- System data ---------------------------------------------------------------

    async def sync_permissions(self) -> None:
        async with transaction(self.session):
            await self.permissions.sync(PERMISSIONS.values())

    async def ensure_system_roles(self, module: str | None) -> None:
        """Create or update the current tenant's copies of the role templates."""
        async with transaction(self.session):
            for template in ROLE_TEMPLATES:
                if template.module != module:
                    continue
                role = await self.roles.get_by_code(template.code)
                if role is None:
                    role = await self.roles.add(
                        Role(
                            code=template.code,
                            name=template.name,
                            module=template.module,
                            is_system=True,
                            grants=[],
                        )
                    )
                role.name = template.name
                role.requires_two_factor = template.requires_two_factor
                self._set_grants(role, template.permissions)
            await self.session.flush()
            self._invalidate()

    # --- Roles ---------------------------------------------------------------------

    async def list_roles(self) -> list[Role]:
        roles = await self.roles.list_all()
        counts = await self.assignments.count_by_role()
        for role in roles:
            role.member_count = counts.get(role.id, 0)
        return roles

    async def get_role(self, role_id: UUID) -> Role:
        role = await self.roles.get(role_id)
        if role is None:
            raise RoleNotFoundError
        role.member_count = len(await self.assignments.members_with(role_id))
        return role

    async def custom_owner_roles(self) -> list[Role]:
        """Custom roles from before the rule that hold what only the owner may have."""
        return await self.roles.custom_with(OWNER_ONLY)

    async def create_role(self, data: RoleCreate, actor: Access) -> Role:
        async with transaction(self.session):
            self._check_not_owner_only(data.permissions)
            self._check_can_grant(actor, data.permissions)
            await self._check_name(data.name)
            # The prefix keeps custom codes apart from the codes of system roles.
            code = f"custom-{slugify(data.name) or uuid4().hex}"
            if await self.roles.get_by_code(code):
                code = f"custom-{uuid4().hex}"
            role = await self.roles.add(
                Role(
                    code=code,
                    name=data.name,
                    description=data.description,
                    requires_two_factor=data.requires_two_factor,
                    grants=[],
                )
            )
            self._set_grants(role, data.permissions)
            await self.session.flush()
            await self.audit.record(
                "rbac.role.create", "role", role.id, after=_snapshot(role)
            )
        return role

    async def update_role(self, role_id: UUID, data: RoleUpdate, actor: Access) -> Role:
        async with transaction(self.session):
            role = await self._get_custom(role_id, actor)
            before = _snapshot(role)
            if data.name and data.name.lower() != role.name.lower():
                await self._check_name(data.name)
            for name in ("name", "description", "requires_two_factor"):
                if (value := getattr(data, name)) is not None:
                    setattr(role, name, value)
            if data.permissions is not None:
                self._check_not_owner_only(data.permissions)
                self._check_can_grant(actor, data.permissions)
                self._set_grants(role, data.permissions)
            await self.session.flush()
            await self.audit.record(
                "rbac.role.update",
                "role",
                role.id,
                before=before,
                after=_snapshot(role),
            )
            self._invalidate()
        return role

    async def delete_role(self, role_id: UUID, actor: Access) -> None:
        async with transaction(self.session):
            role = await self._get_custom(role_id, actor)
            if role.member_count:
                raise RoleInUseError
            await self.audit.record(
                "rbac.role.delete", "role", role.id, before=_snapshot(role)
            )
            await self.roles.delete(role)

    # --- Assignments ---------------------------------------------------------------

    async def roles_of(self, membership_ids: Iterable[UUID]) -> dict[UUID, list[Role]]:
        result: dict[UUID, list[Role]] = defaultdict(list)
        for membership_id, role in await self.assignments.roles_for(membership_ids):
            result[membership_id].append(role)
        return result

    async def members_with(self, role_id: UUID) -> set[UUID]:
        return await self.assignments.members_with(role_id)

    async def holders_of(self, permission_code: str) -> set[UUID]:
        return await self.assignments.holders_of(permission_code)

    async def set_roles(
        self, membership_id: UUID, role_ids: list[UUID], actor: Access
    ) -> None:
        """Replace a member's roles. The actor must cover every role that changes.

        Nobody becomes an owner this way: that would be for good (ADR-020).
        """
        async with transaction(self.session):
            wanted = {role.id: role for role in await self.roles.get_many(role_ids)}
            if len(wanted) != len(set(role_ids)):
                raise RoleNotFoundError
            held = (await self.roles_of([membership_id]))[membership_id]
            current = {role.id: role for role in held}
            for role_id in wanted.keys() - current.keys():
                self._check_not_owner_only(wanted[role_id].permissions)
            for role_id in wanted.keys() ^ current.keys():
                role = wanted.get(role_id) or current[role_id]
                self._check_can_grant(actor, role.permissions)
            await self._replace(membership_id, set(wanted))

    async def assign_system_role(self, membership_id: UUID, code: str) -> None:
        """For our own code, e.g. making the first member the owner."""
        async with transaction(self.session):
            role = await self.roles.get_by_code(code)
            if role is None:
                raise RoleNotFoundError
            await self._replace(membership_id, {role.id})

    async def _replace(self, membership_id: UUID, role_ids: set[UUID]) -> None:
        existing = await self.assignments.list_for(membership_id)
        for assignment in existing:
            if assignment.role_id not in role_ids:
                await self.assignments.delete(assignment)
        for role_id in role_ids - {assignment.role_id for assignment in existing}:
            await self.assignments.add(
                MembershipRole(membership_id=membership_id, role_id=role_id)
            )
        self._invalidate()

    # --- Helpers -------------------------------------------------------------------

    def _invalidate(self) -> None:
        key = _version_key(current_tenant_id(self.session))
        on_commit(self.session, lambda: bump_version(key))

    @staticmethod
    def _check_not_owner_only(permissions: dict[str, Scope]) -> None:
        if OWNER_ONLY & permissions.keys():
            raise OwnerOnlyPermissionError

    @staticmethod
    def _check_can_grant(actor: Access, permissions: dict[str, Scope]) -> None:
        if not covers(actor.permissions, permissions):
            raise GrantExceedsOwnError

    async def _check_name(self, name: str) -> None:
        if await self.roles.is_name_used(name):
            raise RoleNameTakenError

    async def _get_custom(self, role_id: UUID, actor: Access) -> Role:
        role = await self.get_role(role_id)
        if role.is_system:
            raise SystemRoleError
        self._check_can_grant(actor, role.permissions)
        return role

    @staticmethod
    def _set_grants(role: Role, permissions: dict[str, Scope]) -> None:
        for grant in list(role.grants):
            if grant.permission_code not in permissions:
                role.grants.remove(grant)
            else:
                grant.scope = permissions[grant.permission_code]
        existing = {grant.permission_code for grant in role.grants}
        role.grants += [
            RolePermission(tenant_id=role.tenant_id, permission_code=code, scope=scope)
            for code, scope in permissions.items()
            if code not in existing
        ]
