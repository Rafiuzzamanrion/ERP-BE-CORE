from datetime import date
from uuid import UUID

from sqlalchemy import and_, func, or_, select

from app.core.base_repository import BaseRepository, sort_by
from app.core.tenancy import current_tenant_id
from app.modules.hrm_core.constants import (
    EmployeeStatus,
    LifecycleStatus,
    LifecycleType,
)
from app.modules.hrm_core.models.employee_model import Employee, EmployeeJob
from app.modules.hrm_core.models.lifecycle_model import (
    LifecycleAction,
    LifecycleReminder,
)
from app.modules.hrm_core.repositories.employee_repository import shown_on
from app.modules.hrm_core.schemas.lifecycle_schema import DueQuery, LifecycleQuery

OPEN = (
    LifecycleStatus.DRAFT,
    LifecycleStatus.PENDING_APPROVAL,
    LifecycleStatus.APPROVED,
)


def _people(statement, query: LifecycleQuery | DueQuery, only_ids: set[UUID] | None):
    """The filters that look at the employee. `Employee` must be joined already."""
    if only_ids is not None:
        statement = statement.where(Employee.id.in_(only_ids))
    if query.search:
        name = func.concat_ws(" ", Employee.first_name, Employee.last_name)
        word = query.search.strip()
        statement = statement.where(
            or_(
                name.icontains(word, autoescape=True),
                Employee.employee_code.icontains(word, autoescape=True),
            )
        )
    if query.department_id:
        statement = statement.where(EmployeeJob.department_id == query.department_id)
    return statement


class LifecycleRepository(BaseRepository[LifecycleAction]):
    model = LifecycleAction

    async def list_page(
        self, query: LifecycleQuery, today: date, only_ids: set[UUID] | None
    ) -> tuple[list[LifecycleAction], int]:
        statement = (
            self.query()
            .join(Employee, Employee.id == LifecycleAction.employee_id)
            .join(
                EmployeeJob,
                and_(EmployeeJob.employee_id == Employee.id, shown_on(today)),
            )
        )
        statement = _people(statement, query, only_ids)
        for name in ("status", "type"):
            if value := getattr(query, name):
                statement = statement.where(getattr(LifecycleAction, name) == value)
        order = sort_by(
            query.sort,
            {
                "effective_from": LifecycleAction.effective_from,
                "created_at": LifecycleAction.created_at,
            },
        )
        return await self.page(
            statement.order_by(order, LifecycleAction.id.desc()), query
        )

    async def of_employee(self, employee_id: UUID) -> list[LifecycleAction]:
        return await self.all(
            self.query()
            .where(LifecycleAction.employee_id == employee_id)
            .order_by(LifecycleAction.id.desc())
        )

    async def has_open(self, employee_id: UUID, kind: LifecycleType) -> bool:
        statement = self.query().where(
            LifecycleAction.employee_id == employee_id,
            LifecycleAction.type == kind,
            LifecycleAction.status.in_(OPEN),
        )
        return await self.session.scalar(statement) is not None

    async def count_open(self, employee_id: UUID) -> int:
        statement = self.query().where(
            LifecycleAction.employee_id == employee_id,
            LifecycleAction.status.in_(OPEN),
        )
        return (
            await self.session.scalar(
                select(func.count()).select_from(statement.subquery())
            )
            or 0
        )

    async def open_types(self, ids: set[UUID]) -> set[tuple[UUID, LifecycleType]]:
        rows = await self.all(
            self.query().where(
                LifecycleAction.employee_id.in_(ids), LifecycleAction.status.in_(OPEN)
            )
        )
        return {(row.employee_id, row.type) for row in rows}

    async def due_ids(self, today: date) -> list[UUID]:
        rows = await self.all(
            self.query()
            .where(
                LifecycleAction.status == LifecycleStatus.APPROVED,
                LifecycleAction.effective_from <= today,
            )
            .order_by(LifecycleAction.effective_from, LifecycleAction.id)
        )
        return [row.id for row in rows]

    async def employees_with_end(
        self, until: date, today: date, query: DueQuery, only_ids: set[UUID] | None
    ) -> list[Employee]:
        """Whose probation or contract ends by that day, or has ended."""
        statement = (
            select(Employee)
            .where(Employee.tenant_id == current_tenant_id(self.session))
            .join(
                EmployeeJob,
                and_(EmployeeJob.employee_id == Employee.id, shown_on(today)),
            )
            .where(
                Employee.status != EmployeeStatus.SEPARATED,
                or_(
                    and_(
                        Employee.status == EmployeeStatus.PROBATION,
                        Employee.probation_end_date <= until,
                    ),
                    Employee.contract_end_date <= until,
                ),
            )
        )
        return await self.all(_people(statement, query, only_ids))


class LifecycleReminderRepository(BaseRepository[LifecycleReminder]):
    model = LifecycleReminder

    async def sent(self, ids: set[UUID]) -> set[tuple]:
        rows = await self.all(
            self.query().where(LifecycleReminder.employee_id.in_(ids))
        )
        return {(r.employee_id, r.kind, r.due_on, r.reminder_day) for r in rows}
