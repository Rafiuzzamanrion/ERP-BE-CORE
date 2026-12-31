"""Shortcuts to create data through the real services."""

import re
from dataclasses import dataclass
from itertools import count
from uuid import UUID

from app.core.database import session_factory, transaction
from app.core.tenancy import set_tenant
from app.modules.auth.services.session_service import SessionService
from app.modules.rbac.constants import PlatformRole
from app.modules.rbac.services.rbac_service import RbacService
from app.modules.tenants.services.tenant_service import TenantService
from app.modules.users.services.membership_service import MembershipService
from app.modules.users.services.user_service import UserService

PASSWORD = "correct horse battery"
# The defaults of a new company, as PUT /hrm/settings wants them: all at once.
HRM_SETTINGS = {
    "employee_code_pattern": "EMP-{seq:04}",
    "email_document_reminders": False,
    "probation_months": 6,
    "probation_extension_months": 3,
    "confirmation_reminder_days": [30, 7],
    "contract_reminder_days": [60, 30, 7],
}
_number = count(1)


@dataclass(frozen=True)
class Member:
    user_id: UUID
    email: str
    tenant_id: UUID | None
    membership_id: UUID | None
    access_token: str
    refresh_token: str

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.access_token}"}


async def create_user(*, email: str | None = None, verified: bool = True):
    email = email or f"user{next(_number)}@example.com"
    async with session_factory() as session, transaction(session):
        users = UserService(session)
        user = await users.create(email=email, name="Test User", password=PASSWORD)
        if verified:
            await users.mark_email_verified(user.id)
    return user


async def create_tenant(name: str = "Acme") -> UUID:
    async with session_factory() as session:
        return (await TenantService(session).create(name, "trial")).id


async def create_member(
    tenant_id: UUID, role: str = "tenant_owner", *, user=None, two_factor: bool = True
) -> Member:
    """A signed-in member. `role` is the code of a system role."""
    user = user or await create_user()
    async with session_factory() as session:
        await set_tenant(session, tenant_id)
        membership = await MembershipService(session).add_owner(user.id, role)
        pair = await SessionService(session).start(
            user.id, tenant_id, two_factor=two_factor
        )
    return Member(
        user.id,
        user.email,
        tenant_id,
        membership.id,
        pair.access_token,
        pair.refresh_token,
    )


async def create_staff(
    role: PlatformRole = PlatformRole.OWNER, *, two_factor: bool = True
) -> Member:
    user = await create_user()
    async with session_factory() as session:
        await RbacService(session).set_platform_role(user.id, role)
        pair = await SessionService(session).start(user.id, None, two_factor=two_factor)
    return Member(
        user.id, user.email, None, None, pair.access_token, pair.refresh_token
    )


def code_in(message) -> str:
    return re.search(r"\b\d{6}\b", message.text).group()


def token_in(message) -> str:
    return re.search(r"#token=(\S+)", message.text).group(1)
