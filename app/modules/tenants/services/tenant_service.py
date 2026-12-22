from datetime import datetime, timedelta
from itertools import count
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import transaction
from app.core.tenancy import set_tenant
from app.core.text import slugify
from app.core.timezone import utcnow
from app.modules.audit.services.audit_service import AuditService
from app.modules.rbac.services.rbac_service import RbacService
from app.modules.tenants.constants import (
    MODULE_REGISTRY,
    TRIAL_PLAN,
    ModuleStatus,
    SubscriptionStatus,
    TenantStatus,
)
from app.modules.tenants.exceptions import (
    ModuleEndDateError,
    ModuleNotEnabledError,
    PlanNotFoundError,
    TenantNotFoundError,
    TenantStatusError,
    UnknownModuleError,
)
from app.modules.tenants.models.tenant_model import (
    Plan,
    Subscription,
    Tenant,
    TenantModule,
)
from app.modules.tenants.repositories.tenant_repository import (
    PlanRepository,
    SubscriptionRepository,
    TenantModuleRepository,
    TenantRepository,
)
from app.modules.tenants.schemas.tenant_schema import TenantDetail, TenantListQuery


class TenantService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.tenants = TenantRepository(session)
        self.plans = PlanRepository(session)
        self.subscriptions = SubscriptionRepository(session)
        self.modules = TenantModuleRepository(session)
        self.rbac = RbacService(session)
        self.audit = AuditService(session)

    async def get(self, tenant_id: UUID) -> Tenant:
        tenant = await self.tenants.get(tenant_id)
        if tenant is None:
            raise TenantNotFoundError
        return tenant

    async def get_detail(self, tenant_id: UUID) -> TenantDetail:
        tenant = await self.get(tenant_id)
        tenant.subscription = await self.subscriptions.get_for(tenant_id)
        tenant.modules = await self.modules.list_for(tenant_id)
        return TenantDetail.model_validate(tenant)

    async def list_tenants(self, query: TenantListQuery) -> tuple[list[Tenant], int]:
        return await self.tenants.list_page(query)

    async def list_plans(self) -> list[Plan]:
        return await self.plans.all(
            self.plans.query().where(Plan.is_active).order_by(Plan.id)
        )

    async def seed_plans(self, plans: list[dict]) -> None:
        """Add missing plans. Existing ones stay as the owner edited them."""
        async with transaction(self.session):
            for values in plans:
                if not await self.plans.exists(values["code"]):
                    await self.plans.add(Plan(**values))

    async def create(self, name: str, plan_code: str) -> Tenant:
        """Create a tenant with its subscription, modules and system roles.

        Afterwards the session is inside the new tenant.
        """
        async with transaction(self.session):
            plan = await self.plans.get_by_code(plan_code)
            if plan is None:
                raise PlanNotFoundError
            tenant = await self.tenants.add(
                Tenant(name=name, slug=await self._free_slug(name))
            )
            await set_tenant(self.session, tenant.id)
            now = utcnow()
            subscription = await self.subscriptions.add(
                Subscription(
                    tenant_id=tenant.id,
                    plan_id=plan.id,
                    status=SubscriptionStatus.TRIALING
                    if plan_code == TRIAL_PLAN
                    else SubscriptionStatus.ACTIVE,
                    period_start=now,
                    period_end=now + timedelta(days=plan.period_days),
                )
            )
            await self.rbac.ensure_system_roles(None)
            for code in plan.module_codes:
                await self._enable(tenant.id, code, subscription.period_end)
        return tenant

    async def suspend(self, tenant_id: UUID, reason: str) -> Tenant:
        """Block access. Nothing is deleted, so `resume` restores everything."""
        return await self._set_status(tenant_id, TenantStatus.SUSPENDED, reason)

    async def resume(self, tenant_id: UUID) -> Tenant:
        return await self._set_status(tenant_id, TenantStatus.ACTIVE, None)

    async def grant_module(
        self, tenant_id: UUID, code: str, valid_until: datetime | None
    ) -> TenantModule:
        if valid_until is not None and valid_until <= utcnow():
            raise ModuleEndDateError
        async with transaction(self.session):
            await self.get(tenant_id)
            existing = await self.modules.get_one(tenant_id, code)
            before = self._module_state(existing)
            await set_tenant(self.session, tenant_id)
            module = await self._enable(tenant_id, code, valid_until)
            await self.audit.record_platform(
                "platform.module.grant",
                "module",
                module.id,
                tenant_id=tenant_id,
                before=before,
                after=self._module_state(module),
            )
        return module

    async def revoke_module(self, tenant_id: UUID, code: str) -> TenantModule:
        """Block the module. The tenant's data and roles stay as they are."""
        async with transaction(self.session):
            module = await self.modules.get_one(tenant_id, code)
            if module is None:
                raise UnknownModuleError
            before = self._module_state(module)
            module.status = ModuleStatus.REVOKED
            await self.audit.record_platform(
                "platform.module.revoke",
                "module",
                module.id,
                tenant_id=tenant_id,
                before=before,
                after=self._module_state(module),
            )
        return module

    async def active_modules(self, tenant_id: UUID) -> set[str]:
        return await self.modules.active_codes(tenant_id)

    async def check_module(self, tenant_id: UUID, code: str) -> None:
        if code not in await self.active_modules(tenant_id):
            raise ModuleNotEnabledError

    async def sync_system_roles(self) -> None:
        """Bring every tenant's system roles up to date with the code."""
        for tenant in await self.tenants.all():
            await set_tenant(self.session, tenant.id)
            await self.rbac.ensure_system_roles(None)
            for module in await self.modules.list_for(tenant.id):
                await self.rbac.ensure_system_roles(module.module_code)
        await set_tenant(self.session, None)

    async def _enable(
        self, tenant_id: UUID, code: str, valid_until: datetime | None
    ) -> TenantModule:
        if code not in MODULE_REGISTRY:
            raise UnknownModuleError
        module = await self.modules.get_one(tenant_id, code)
        if module is None:
            module = TenantModule(tenant_id=tenant_id, module_code=code)
        module.status = ModuleStatus.ACTIVE
        module.valid_until = valid_until
        await self.modules.add(module)
        await self.rbac.ensure_system_roles(code)
        return module

    async def _set_status(
        self, tenant_id: UUID, status: TenantStatus, reason: str | None
    ) -> Tenant:
        async with transaction(self.session):
            tenant = await self.tenants.get(tenant_id, for_update=True)
            if tenant is None:
                raise TenantNotFoundError
            if tenant.status == status:
                raise TenantStatusError
            before = {"status": tenant.status, "reason": tenant.suspension_reason}
            suspended = status is TenantStatus.SUSPENDED
            tenant.status = status
            tenant.suspended_at = utcnow() if suspended else None
            tenant.suspension_reason = reason
            await self.audit.record_platform(
                f"platform.tenant.{'suspend' if suspended else 'resume'}",
                "tenant",
                tenant_id,
                tenant_id=tenant_id,
                before=before,
                after={"status": status, "reason": reason},
            )
        return tenant

    async def _free_slug(self, name: str) -> str:
        base = slugify(name) or "company"
        taken = await self.tenants.slugs_like(base)
        return next(
            slug
            for number in count(1)
            if (slug := base if number == 1 else f"{base}-{number}") not in taken
        )

    @staticmethod
    def _module_state(module: TenantModule | None) -> dict | None:
        if module is None:
            return None
        return {
            "module": module.module_code,
            "status": module.status,
            "valid_until": module.valid_until,
        }
