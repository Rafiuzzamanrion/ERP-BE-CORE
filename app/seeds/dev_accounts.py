"""Accounts for local development only. Every one uses DEV_PASSWORD."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import transaction
from app.core.tenancy import set_identity, set_tenant
from app.modules.rbac.constants import OWNER_ROLE, PlatformRole
from app.modules.rbac.services.rbac_service import RbacService
from app.modules.tenants.constants import TRIAL_PLAN
from app.modules.tenants.services.tenant_service import TenantService
from app.modules.users.services.membership_service import MembershipService
from app.modules.users.services.user_service import UserService

DEV_PASSWORD = "dev-only-password"  # noqa: S105
PLATFORM_OWNER = "platform@dev.example.com"
DEV_COMPANY = "Dev Company"
SECOND_COMPANY = "Second Company"
# Email, name, company, role. The owner comes first: adding them creates the company.
MEMBERS = [
    ("owner@dev.example.com", "Dev Owner", DEV_COMPANY, OWNER_ROLE),
    ("employee@dev.example.com", "Dev Employee", DEV_COMPANY, "employee"),
    ("owner2@dev.example.com", "Second Owner", SECOND_COMPANY, OWNER_ROLE),
    ("hr@dev.example.com", "Harun Sample", DEV_COMPANY, "hr_manager"),
    ("officer@dev.example.com", "Olive Sample", DEV_COMPANY, "hr_officer"),
]


async def seed_dev_accounts(session: AsyncSession) -> None:
    """Add the accounts that are missing. Existing ones stay as they are."""
    users = UserService(session)
    async with transaction(session):
        if not await users.find_by_email(PLATFORM_OWNER):
            user = await _create(users, PLATFORM_OWNER, "Platform Owner")
            await RbacService(session).set_platform_role(user.id, PlatformRole.OWNER)
        for email, name, company, role in MEMBERS:
            if await users.find_by_email(email):
                continue
            user = await _create(users, email, name)
            if role == OWNER_ROLE:
                await TenantService(session).create(company, TRIAL_PLAN)
            else:
                await set_tenant(session, await company_of(session, company))
            await MembershipService(session).add_owner(user.id, role)
    await set_tenant(session, None)


async def _create(users: UserService, email: str, name: str):
    user = await users.create(email=email, name=name, password=DEV_PASSWORD)
    await users.mark_email_verified(user.id)
    return user


async def account_of(session: AsyncSession, email: str) -> UUID:
    return (await UserService(session).find_by_email(email)).id


async def company_of(session: AsyncSession, name: str) -> UUID:
    """The company of the test owner, even if somebody registered the same name."""
    owner = next(m[0] for m in MEMBERS if m[2:] == (name, OWNER_ROLE))
    user_id = await account_of(session, owner)
    memberships = await MembershipService(session).list_of_user(user_id)
    await set_identity(session, None)
    names = await TenantService(session).names_of({m.tenant_id for m in memberships})
    return next(key for key, value in names.items() if value == name)
