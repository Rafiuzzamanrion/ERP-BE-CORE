from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import transaction
from app.modules.audit.services.audit_service import AuditService
from app.modules.rbac.constants import OWNER_ROLE
from app.modules.tenants.models.tenant_model import Tenant
from app.modules.tenants.schemas.tenant_schema import TenantCreate
from app.modules.tenants.services.tenant_service import TenantService
from app.modules.users.services.membership_service import MembershipService


class PlatformTenantService:
    """Creating a tenant for a client: the owner gets an invitation by email."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.tenants = TenantService(session)
        self.members = MembershipService(session)
        self.audit = AuditService(session)

    async def create(self, data: TenantCreate) -> Tenant:
        async with transaction(self.session):
            tenant = await self.tenants.create(data.name, data.plan_code)
            await self.members.invite_with_system_role(
                data.owner_email, data.owner_name, OWNER_ROLE
            )
            await self.audit.record_platform(
                "platform.tenant.create",
                "tenant",
                tenant.id,
                tenant_id=tenant.id,
                after={
                    "name": tenant.name,
                    "slug": tenant.slug,
                    "plan": data.plan_code,
                },
            )
        return tenant
