"""Accounts for local development only. Every one uses DEV_PASSWORD."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import transaction
from app.core.tenancy import set_tenant
from app.modules.rbac.constants import OWNER_ROLE, PlatformRole
from app.modules.rbac.services.rbac_service import RbacService
from app.modules.tenants.constants import TRIAL_PLAN
from app.modules.tenants.services.tenant_service import TenantService
from app.modules.users.services.membership_service import MembershipService
from app.modules.users.services.user_service import UserService

DEV_PASSWORD = "dev-only-password"  # noqa: S105
PLATFORM_OWNER = "platform@dev.example.com"
# Email, name, company, role. The owner comes first: adding them creates the company.
MEMBERS = [
    ("owner@dev.example.com", "Dev Owner", "Dev Company", OWNER_ROLE),
    ("employee@dev.example.com", "Dev Employee", "Dev Company", "employee"),
    ("owner2@dev.example.com", "Second Owner", "Second Company", OWNER_ROLE),
]


async def seed_dev_accounts(session: AsyncSession) -> None:
    users = UserService(session)
    async with transaction(session):
        if await users.find_by_email(PLATFORM_OWNER):
            return
        user = await users.create(
            email=PLATFORM_OWNER, name="Platform Owner", password=DEV_PASSWORD
        )
        await users.mark_email_verified(user.id)
        await RbacService(session).set_platform_role(user.id, PlatformRole.OWNER)
        for email, name, company, role in MEMBERS:
            user = await users.create(email=email, name=name, password=DEV_PASSWORD)
            await users.mark_email_verified(user.id)
            if role == OWNER_ROLE:
                await TenantService(session).create(company, TRIAL_PLAN)
            await MembershipService(session).add_owner(user.id, role)
    await set_tenant(session, None)
