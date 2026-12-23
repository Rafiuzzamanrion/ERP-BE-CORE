from enum import StrEnum
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import transaction
from app.modules.audit.services.audit_service import AuditService
from app.modules.auth.schemas.auth_schema import TenantOption
from app.modules.tenants.constants import TenantStatus
from app.modules.tenants.services.tenant_service import TenantService
from app.modules.users.constants import MembershipStatus
from app.modules.users.services.membership_service import MembershipService


class SignInEvent(StrEnum):
    """Codes in the audit log. The first two words must not contain "_"."""

    SUCCESS = "auth.login.success"
    FAILURE = "auth.login.failure"
    CODE_FAILURE = "auth.code.failure"
    CODE_LOCKOUT = "auth.code.lockout"
    LOGOUT = "auth.session.logout"
    SESSION_END = "auth.session.end"
    TOKEN_REUSE = "auth.session.reuse"  # noqa: S105
    TENANT_SWITCH = "auth.tenant.switch"


class SignInLogService:
    """Who signed in, or tried to (ADR-028).

    An event goes to the log of the company it belongs to, and to the platform's log
    when there is none. What somebody typed is never stored, not even an unknown
    address: people type passwords into the wrong field.
    """

    def __init__(self, session: AsyncSession):
        self.session = session
        self.members = MembershipService(session)
        self.tenants = TenantService(session)
        self.audit = AuditService(session)

    async def tenants_of(self, user_id: UUID) -> list[TenantOption]:
        tenants = [
            await self.tenants.get(membership.tenant_id)
            for membership in await self.members.list_of_user(user_id)
            if membership.status is MembershipStatus.ACTIVE
        ]
        return [
            TenantOption(
                id=tenant.id,
                name=tenant.name,
                slug=tenant.slug,
                suspended=tenant.status is TenantStatus.SUSPENDED,
            )
            for tenant in tenants
        ]

    async def home_of(self, user_id: UUID) -> UUID | None:
        """The company that signing in opens.

        One that works comes first. A suspended one is still chosen if it is the only
        one, so that the person is told why they cannot continue.
        """
        tenants = await self.tenants_of(user_id)
        tenants.sort(key=lambda tenant: tenant.suspended)
        return tenants[0].id if tenants else None

    async def record(
        self, event: SignInEvent, user_id: UUID | None, tenant_id: UUID | None, **after
    ) -> None:
        async with transaction(self.session):
            await self.audit.record_for(tenant_id, event, "user", user_id, after=after)

    async def record_session_end(
        self, session_id: UUID, tenant_id: UUID | None
    ) -> None:
        async with transaction(self.session):
            await self.audit.record_for(
                tenant_id, SignInEvent.SESSION_END, "session", session_id
            )

    async def record_failure(
        self, event: SignInEvent, user_id: UUID | None, **after
    ) -> None:
        """Before anybody is signed in, so the company has to be looked up."""
        home = await self.home_of(user_id) if user_id else None
        await self.record(event, user_id, home, **after)
