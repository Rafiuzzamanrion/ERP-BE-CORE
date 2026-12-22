from uuid import UUID

from sqlalchemy import or_, select

from app.core.base_repository import BaseRepository
from app.core.timezone import utcnow
from app.modules.tenants.constants import ModuleStatus
from app.modules.tenants.models.tenant_model import (
    Plan,
    Subscription,
    Tenant,
    TenantModule,
)
from app.modules.tenants.schemas.tenant_schema import TenantListQuery


class TenantRepository(BaseRepository[Tenant]):
    model = Tenant

    async def list_page(self, query: TenantListQuery) -> tuple[list[Tenant], int]:
        statement = self.query()
        if query.search:
            statement = statement.where(
                Tenant.name.icontains(query.search, autoescape=True)
                | Tenant.slug.icontains(query.search, autoescape=True)
            )
        if query.status:
            statement = statement.where(Tenant.status == query.status)
        return await self.page(statement.order_by(Tenant.id.desc()), query)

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

    async def exists(self, code: str) -> bool:
        statement = self.query().where(Plan.code == code)
        return await self.session.scalar(statement) is not None


class SubscriptionRepository(BaseRepository[Subscription]):
    model = Subscription

    async def get_for(self, tenant_id: UUID) -> Subscription:
        result = await self.session.scalars(
            self.query().where(Subscription.tenant_id == tenant_id)
        )
        return result.one()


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

    async def active_codes(self, tenant_id: UUID) -> set[str]:
        return set(
            await self.session.scalars(
                select(TenantModule.module_code).where(
                    TenantModule.tenant_id == tenant_id,
                    TenantModule.status == ModuleStatus.ACTIVE,
                    or_(
                        TenantModule.valid_until.is_(None),
                        TenantModule.valid_until > utcnow(),
                    ),
                )
            )
        )
