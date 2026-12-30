from uuid import UUID

from sqlalchemy import ColumnElement, and_, func, or_, select

from app.core.base_repository import BaseRepository, sort_by
from app.core.timezone import utcnow
from app.modules.tenants.constants import ModuleStatus, TenantStatus
from app.modules.tenants.models.tenant_model import (
    Plan,
    Subscription,
    Tenant,
    TenantModule,
)
from app.modules.tenants.schemas.tenant_schema import TenantListQuery


class TenantRepository(BaseRepository[Tenant]):
    model = Tenant

    async def get_many(self, tenant_ids: set[UUID]) -> list[Tenant]:
        return await self.all(self.query().where(Tenant.id.in_(tenant_ids)))

    async def list_page(self, query: TenantListQuery) -> tuple[list[Tenant], int]:
        statement = self.query()
        if query.search:
            statement = statement.where(
                Tenant.name.icontains(query.search, autoescape=True)
                | Tenant.slug.icontains(query.search, autoescape=True)
            )
        if query.status:
            statement = statement.where(Tenant.status == query.status)
        if query.plan:
            statement = (
                statement.join(Subscription, Subscription.tenant_id == Tenant.id)
                .join(Plan, Plan.id == Subscription.plan_id)
                .where(Plan.code == query.plan)
            )
        order = sort_by(
            query.sort,
            # Ids are in the order of creation.
            {"name": func.lower(Tenant.name), "created_at": Tenant.id},
        )
        return await self.page(statement.order_by(order, Tenant.id), query)

    async def slugs_like(self, base: str) -> set[str]:
        return set(
            await self.session.scalars(
                select(Tenant.slug).where(Tenant.slug.startswith(base, autoescape=True))
            )
        )


class PlanRepository(BaseRepository[Plan]):
    model = Plan

    async def get_by_code(self, code: str) -> Plan | None:
        return await self.session.scalar(
            self.query().where(Plan.code == code, Plan.is_active)
        )

    async def of_tenants(self, tenant_ids: list[UUID]) -> dict[UUID, Plan]:
        rows = await self.session.execute(
            select(Subscription.tenant_id, Plan)
            .join(Plan, Plan.id == Subscription.plan_id)
            .where(Subscription.tenant_id.in_(tenant_ids))
        )
        return {tenant_id: plan for tenant_id, plan in rows}

    async def exists(self, code: str) -> bool:
        statement = self.query().where(Plan.code == code)
        return await self.session.scalar(statement) is not None


class SubscriptionRepository(BaseRepository[Subscription]):
    model = Subscription

    async def get_for(
        self, tenant_id: UUID, *, for_update: bool = False
    ) -> Subscription:
        statement = self.query().where(Subscription.tenant_id == tenant_id)
        if for_update:
            statement = statement.with_for_update().execution_options(
                populate_existing=True
            )
        return (await self.session.scalars(statement)).one()


class TenantModuleRepository(BaseRepository[TenantModule]):
    model = TenantModule

    async def list_for(self, tenant_id: UUID) -> list[TenantModule]:
        return await self.all(
            self.query()
            .where(TenantModule.tenant_id == tenant_id)
            .order_by(TenantModule.module_code)
        )

    async def get_one(self, tenant_id: UUID, code: str) -> TenantModule | None:
        return await self.session.scalar(
            self.query().where(
                TenantModule.tenant_id == tenant_id, TenantModule.module_code == code
            )
        )

    async def tenants_with(self, code: str) -> list[UUID]:
        """Companies that can use the module today and are not suspended."""
        return list(
            await self.session.scalars(
                select(TenantModule.tenant_id)
                .join(Tenant, Tenant.id == TenantModule.tenant_id)
                .where(
                    TenantModule.module_code == code,
                    Tenant.status == TenantStatus.ACTIVE,
                    self._is_active(),
                )
                .order_by(TenantModule.tenant_id)
            )
        )

    async def active_codes(self, tenant_id: UUID) -> set[str]:
        return set(
            await self.session.scalars(
                select(TenantModule.module_code).where(
                    TenantModule.tenant_id == tenant_id,
                    self._is_active(),
                )
            )
        )

    @staticmethod
    def _is_active() -> ColumnElement[bool]:
        return and_(
            TenantModule.status == ModuleStatus.ACTIVE,
            or_(
                TenantModule.valid_until.is_(None),
                TenantModule.valid_until > utcnow(),
            ),
        )
