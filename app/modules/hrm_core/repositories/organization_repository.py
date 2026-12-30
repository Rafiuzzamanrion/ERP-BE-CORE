from collections.abc import Iterable
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.base_repository import BaseRepository, sort_by
from app.core.tenancy import current_tenant_id
from app.modules.hrm_core.constants import DEFAULT_CODE_PATTERN
from app.modules.hrm_core.models.organization_model import (
    Department,
    HrmSettings,
    LegalEntity,
    OrgUnit,
)
from app.modules.hrm_core.schemas.organization_schema import OrgQuery


class OrgRepository(BaseRepository[OrgUnit]):
    """The same queries for all six kinds of records."""

    def __init__(self, session: AsyncSession, model: type[OrgUnit]):
        super().__init__(session)
        self.model = model

    async def list_page(self, query: OrgQuery) -> tuple[list[OrgUnit], int]:
        model, statement = self.model, self.query()
        code = getattr(model, "code", None)
        if query.state != "all":
            is_active = model.archived_at.is_(None)
            statement = statement.where(
                is_active if query.state == "active" else ~is_active
            )
        if query.search:
            columns = [model.name] if code is None else [model.name, code]
            statement = statement.where(
                or_(*(c.icontains(query.search, autoescape=True) for c in columns))
            )
        by_name = func.lower(model.name)
        order = sort_by(
            query.sort,
            {
                "name": by_name,
                "code": by_name if code is None else func.lower(code),
                "rank": getattr(model, "rank", by_name),
            },
        )
        return await self.page(statement.order_by(order, model.id), query)

    async def many(self, ids: Iterable[UUID | None]) -> dict[UUID, OrgUnit]:
        wanted = set(ids) - {None}
        if not wanted:
            return {}
        rows = await self.all(self.query().where(self.model.id.in_(wanted)))
        return {row.id: row for row in rows}

    async def find_same(self, column: str, value: str) -> OrgUnit | None:
        """Upper and lower case count as the same."""
        attribute = getattr(self.model, column)
        return await self.session.scalar(
            self.query().where(func.lower(attribute) == value.lower()).limit(1)
        )

    async def count_active(self, column: str, value: UUID) -> int:
        statement = select(func.count()).select_from(
            self.query()
            .where(
                getattr(self.model, column) == value, self.model.archived_at.is_(None)
            )
            .subquery()
        )
        return await self.session.scalar(statement) or 0


class LegalEntityRepository(OrgRepository):
    def __init__(self, session: AsyncSession):
        super().__init__(session, LegalEntity)

    async def default(self) -> LegalEntity | None:
        return await self.session.scalar(self.query().where(LegalEntity.is_default))


class DepartmentRepository(OrgRepository):
    def __init__(self, session: AsyncSession):
        super().__init__(session, Department)

    async def active(self) -> list[Department]:
        return await self.all(
            self.query()
            .where(Department.archived_at.is_(None))
            .order_by(func.lower(Department.name))
        )

    async def parents(self) -> dict[UUID, UUID | None]:
        return {row.id: row.parent_id for row in await self.all()}

    async def headed_by(self, employee_id: UUID) -> int:
        return await self.count_active("head_employee_id", employee_id)


class SettingsRepository(BaseRepository[HrmSettings]):
    model = HrmSettings

    async def _ensure(self) -> None:
        await self.session.execute(
            insert(HrmSettings)
            .values(
                tenant_id=current_tenant_id(self.session),
                employee_code_pattern=DEFAULT_CODE_PATTERN,
            )
            .on_conflict_do_nothing(index_elements=["tenant_id"])
        )

    async def read(self) -> HrmSettings:
        settings = await self.session.scalar(self.query())
        return settings or await self.lock()

    async def lock(self) -> HrmSettings:
        """Locked until the transaction ends.

        For what two people must not do at the same moment: taking a code, changing
        who reports to whom, archiving what somebody else is about to choose.
        """
        await self._ensure()
        statement = self.query().with_for_update()
        return (
            await self.session.scalars(
                statement.execution_options(populate_existing=True)
            )
        ).one()
