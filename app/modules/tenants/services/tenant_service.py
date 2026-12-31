from datetime import datetime, timedelta
from itertools import count
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import transaction
from app.core.tenancy import set_tenant
from app.core.text import slugify
from app.core.timezone import utcnow
from app.integrations.storage.cloudinary import StoredImage
from app.integrations.storage.images import swap_image
from app.modules.approvals.services.workflow_service import WorkflowService
from app.modules.audit.services.audit_service import AuditService
from app.modules.hrm_core.services.organization_service import OrganizationService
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
    PlanUnchangedError,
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
from app.modules.tenants.schemas.tenant_schema import (
    PlanUpdate,
    TenantDetail,
    TenantListItem,
    TenantListQuery,
    TenantUpdate,
)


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

    async def names_of(self, tenant_ids: set[UUID | None]) -> dict[UUID, str]:
        tenants = await self.tenants.get_many(tenant_ids - {None})
        return {tenant.id: tenant.name for tenant in tenants}

    async def get_detail(self, tenant_id: UUID) -> TenantDetail:
        tenant = await self.get(tenant_id)
        tenant.subscription = await self.subscriptions.get_for(tenant_id)
        tenant.modules = await self.modules.list_for(tenant_id)
        tenant.plan = await self.plans.get(tenant.subscription.plan_id)
        return TenantDetail.model_validate(tenant)

    async def list_tenants(
        self, query: TenantListQuery
    ) -> tuple[list[TenantListItem], int]:
        tenants, total = await self.tenants.list_page(query)
        plans = await self.plans.of_tenants([tenant.id for tenant in tenants])
        for tenant in tenants:
            tenant.plan = plans[tenant.id]
        return [TenantListItem.model_validate(tenant) for tenant in tenants], total

    async def all_ids(self) -> list[UUID]:
        return [tenant.id for tenant in await self.tenants.all()]

    async def update(self, tenant_id: UUID, data: TenantUpdate) -> TenantDetail:
        async with transaction(self.session):
            tenant = await self.get(tenant_id)
            changes = data.model_dump(exclude_none=True)
            before = {name: getattr(tenant, name) for name in changes}
            for name, value in changes.items():
                setattr(tenant, name, value)
            await self._record_update(tenant_id, before, changes)
        return await self.get_detail(tenant_id)

    async def set_logo(
        self, tenant_id: UUID, image: StoredImage | None
    ) -> TenantDetail:
        async with transaction(self.session):
            tenant = await self.get(tenant_id)
            before = {"logo_url": tenant.logo_url}
            swap_image(self.session, tenant, "logo", image)
            await self._record_update(tenant_id, before, {"logo_url": tenant.logo_url})
        return await self.get_detail(tenant_id)

    async def _record_update(self, tenant_id: UUID, before: dict, after: dict) -> None:
        if before != after:
            await self.audit.record(
                "tenants.tenant.update", "tenant", tenant_id, before=before, after=after
            )

    async def list_plans(self) -> list[Plan]:
        return await self.plans.all(
            self.plans.query().where(Plan.is_active).order_by(Plan.id)
        )

    async def update_plan(self, code: str, data: PlanUpdate) -> Plan:
        """Companies on the plan keep their modules and period until they change plan.
        A new user limit counts from the next invitation."""
        async with transaction(self.session):
            plan = await self._get_plan(code)
            changes = {
                name: value
                for name, value in data.model_dump(exclude_unset=True).items()
                if value is not None or name in ("price_minor", "max_users")
            }
            if "module_codes" in changes:
                # In the order of the registry, each one once.
                wanted = set(changes["module_codes"])
                if wanted - MODULE_REGISTRY.keys():
                    raise UnknownModuleError
                changes["module_codes"] = [m for m in MODULE_REGISTRY if m in wanted]
            before = {name: getattr(plan, name) for name in changes}
            for name, value in changes.items():
                setattr(plan, name, value)
            await self.audit.record_platform(
                "platform.plan.edit", "plan", plan.id, before=before, after=changes
            )
        return plan

    async def change_plan(self, tenant_id: UUID, code: str) -> None:
        """Start a new period on another plan. Modules granted by hand stay."""
        async with transaction(self.session):
            await self.get(tenant_id)
            new = await self._get_plan(code)
            subscription = await self.subscriptions.get_for(tenant_id, for_update=True)
            if subscription.plan_id == new.id:
                raise PlanUnchangedError
            old = await self.plans.get(subscription.plan_id)
            await set_tenant(self.session, tenant_id)
            self._start_period(subscription, new)
            for module in await self.modules.list_for(tenant_id):
                if module.module_code in set(old.module_codes) - set(new.module_codes):
                    module.status = ModuleStatus.REVOKED
            for module_code in new.module_codes:
                if module_code in old.module_codes or not await self._is_granted_beyond(
                    tenant_id, module_code, subscription.period_end
                ):
                    await self._enable(tenant_id, module_code, subscription.period_end)
            await self.audit.record_platform(
                "platform.tenant.change_plan",
                "tenant",
                tenant_id,
                tenant_id=tenant_id,
                before={"plan": old.code},
                after={"plan": new.code},
            )

    async def lock_user_limit(self, tenant_id: UUID) -> int | None:
        """How many users the plan allows. Locked until the transaction ends."""
        subscription = await self.subscriptions.get_for(tenant_id, for_update=True)
        return (await self.plans.get(subscription.plan_id)).max_users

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
            plan = await self._get_plan(plan_code)
            tenant = await self.tenants.add(
                Tenant(name=name, slug=await self._free_slug(name))
            )
            await set_tenant(self.session, tenant.id)
            subscription = Subscription(tenant_id=tenant.id)
            self._start_period(subscription, plan)
            await self.subscriptions.add(subscription)
            await self.rbac.ensure_system_roles(None)
            for code in plan.module_codes:
                await self._enable(tenant.id, code, subscription.period_end)
            await OrganizationService(self.session).ensure_defaults(name)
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

    async def ids_with_module(self, code: str) -> list[UUID]:
        """For jobs: the companies that can use the module today."""
        return await self.modules.tenants_with(code)

    async def check_module(self, tenant_id: UUID, code: str) -> None:
        if code not in await self.active_modules(tenant_id):
            raise ModuleNotEnabledError

    async def sync_system_data(self) -> None:
        """Bring what every tenant has from us up to date with the code."""
        for tenant in await self.tenants.all():
            await set_tenant(self.session, tenant.id)
            await self.rbac.ensure_system_roles(None)
            for module in await self.modules.list_for(tenant.id):
                await self.rbac.ensure_system_roles(module.module_code)
                await WorkflowService(self.session).ensure_defaults(module.module_code)
            await OrganizationService(self.session).ensure_defaults(tenant.name)
        await set_tenant(self.session, None)

    async def _get_plan(self, code: str) -> Plan:
        plan = await self.plans.get_by_code(code)
        if plan is None:
            raise PlanNotFoundError
        return plan

    @staticmethod
    def _start_period(subscription: Subscription, plan: Plan) -> None:
        subscription.plan_id = plan.id
        subscription.status = (
            SubscriptionStatus.TRIALING
            if plan.code == TRIAL_PLAN
            else SubscriptionStatus.ACTIVE
        )
        subscription.period_start = utcnow()
        subscription.period_end = subscription.period_start + timedelta(
            days=plan.period_days
        )

    async def _is_granted_beyond(
        self, tenant_id: UUID, code: str, moment: datetime
    ) -> bool:
        """Whether staff already gave the module for longer than that."""
        module = await self.modules.get_one(tenant_id, code)
        return (
            module is not None
            and module.status is ModuleStatus.ACTIVE
            and (module.valid_until is None or module.valid_until > moment)
        )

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
        await WorkflowService(self.session).ensure_defaults(code)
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
