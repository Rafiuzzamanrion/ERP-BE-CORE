from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import transaction
from app.core.tenancy import set_tenant
from app.modules.audit.services.audit_service import AuditService
from app.modules.rbac.constants import OWNER_ROLE
from app.modules.tenants.models.tenant_model import Tenant
from app.modules.tenants.schemas.tenant_schema import (
    PlatformTenantDetail,
    TenantCreate,
)
from app.modules.tenants.services.tenant_service import TenantService
from app.modules.users.services.membership_service import MembershipService


class PlatformTenantService:
    """What platform staff do with tenants that also involves their members."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.tenants = TenantService(session)
        self.members = MembershipService(session)
        self.audit = AuditService(session)

    async def get_detail(self, tenant_id: UUID) -> PlatformTenantDetail:
        detail = await self.tenants.get_detail(tenant_id)
        await set_tenant(self.session, tenant_id)
        return PlatformTenantDetail(
            **detail.model_dump(), member_count=await self.members.count_seats()
        )

    async def change_plan(self, tenant_id: UUID, code: str) -> PlatformTenantDetail:
        await self.tenants.change_plan(tenant_id, code)
        return await self.get_detail(tenant_id)

    async def create(self, data: TenantCreate) -> Tenant:
        """The owner gets an invitation by email."""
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
