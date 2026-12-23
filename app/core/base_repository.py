from uuid import UUID

from sqlalchemy import ColumnElement, Select, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.base_model import Base
from app.core.pagination import ListQuery
from app.core.tenancy import TenantMixin, current_tenant_id


def sort_by(sort: str, columns: dict[str, ColumnElement]) -> ColumnElement:
    """The order for a name from the query, where "-name" means descending."""
    column = columns[sort.removeprefix("-")]
    return column.desc().nulls_last() if sort.startswith("-") else column.asc()


class BaseRepository[M: Base]:
    """Every query of a module goes through a repository.

    Start from `self.query()`: for tenant models it always filters by current tenant.
    """

    model: type[M]

    def __init__(self, session: AsyncSession):
        self.session = session

    @property
    def is_tenant_model(self) -> bool:
        return issubclass(self.model, TenantMixin)

    def query(self) -> Select[tuple[M]]:
        statement = select(self.model)
        if self.is_tenant_model:
            statement = statement.where(
                self.model.tenant_id == current_tenant_id(self.session)
            )
        return statement

    async def get(self, entity_id: UUID, *, for_update: bool = False) -> M | None:
        statement = self.query().where(self.model.id == entity_id)
        if for_update:
            # populate_existing: a copy loaded before the lock may be out of date.
            statement = statement.with_for_update(of=self.model).execution_options(
                populate_existing=True
            )
        return await self.session.scalar(statement)

    async def all(self, statement: Select[tuple[M]] | None = None) -> list[M]:
        return list(
            await self.session.scalars(self.query() if statement is None else statement)
        )

    async def page(
        self, statement: Select[tuple[M]], query: ListQuery
    ) -> tuple[list[M], int]:
        total = await self.session.scalar(
            select(func.count()).select_from(
                statement.with_only_columns(self.model.id).order_by(None).subquery()
            )
        )
        rows = await self.all(statement.offset(query.offset).limit(query.limit))
        return rows, total or 0

    async def add(self, entity: M) -> M:
        if self.is_tenant_model:
            tenant_id = current_tenant_id(self.session)
            if entity.tenant_id not in (None, tenant_id):
                raise RuntimeError("Entity belongs to another tenant")
            entity.tenant_id = tenant_id
        self.session.add(entity)
        await self.session.flush()
        return entity

    async def delete(self, entity: M) -> None:
        await self.session.delete(entity)
        await self.session.flush()

    async def delete_where(self, condition: ColumnElement[bool]) -> int:
        """Delete many rows without loading them. For cleaning technical tables."""
        if self.is_tenant_model:
            raise RuntimeError("Tenant data is never deleted in bulk")
        result = await self.session.execute(delete(self.model).where(condition))
        return result.rowcount
