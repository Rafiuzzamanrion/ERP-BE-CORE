from collections.abc import Iterable
from datetime import date
from uuid import UUID

from sqlalchemy import ColumnElement, Select, and_, func, or_, select
from sqlalchemy.orm import load_only

from app.core.base_repository import BaseRepository, sort_by
from app.core.tenancy import current_tenant_id
from app.modules.hrm_core.constants import JobReason
from app.modules.hrm_core.models.employee_model import (
    CustomField,
    EmergencyContact,
    Employee,
    EmployeeJob,
)
from app.modules.hrm_core.schemas.employee_schema import EmployeeFilter
from app.modules.hrm_core.services.reporting_rules import Line


def shown_on(day: date) -> ColumnElement[bool]:
    """The one row per employee that `job_history_rules.shown_on` picks."""
    return and_(
        or_(EmployeeJob.effective_from <= day, EmployeeJob.reason == JobReason.HIRE),
        or_(EmployeeJob.effective_to.is_(None), EmployeeJob.effective_to >= day),
    )


def _not_over(day: date) -> ColumnElement[bool]:
    return or_(EmployeeJob.effective_to.is_(None), EmployeeJob.effective_to >= day)


class EmployeeRepository(BaseRepository[Employee]):
    model = Employee

    async def by_user(self, user_id: UUID) -> Employee | None:
        return await self.session.scalar(
            self.query().where(Employee.user_id == user_id)
        )

    async def many(self, ids: Iterable[UUID | None]) -> dict[UUID, Employee]:
        wanted = set(ids) - {None}
        if not wanted:
            return {}
        rows = await self.all(self.query().where(Employee.id.in_(wanted)))
        return {row.id: row for row in rows}

    async def identities(self) -> list[Employee]:
        """What must be unique, of everybody. Reads no encrypted column."""
        return await self.all(
            self.query().options(
                load_only(
                    Employee.employee_code,
                    Employee.work_email,
                    Employee.nid_index,
                    raiseload=True,
                )
            )
        )

    async def has_code(self, code: str) -> bool:
        statement = self.query().where(Employee.employee_code == code)
        return await self.session.scalar(statement) is not None

    def filtered(
        self,
        filters: EmployeeFilter,
        today: date,
        *,
        only_ids: set[UUID] | None,
        number_indexes: tuple[str, str] | None,
    ) -> Select[tuple[Employee]]:
        """`number_indexes`: blind indexes of the search word as an NID and passport."""
        full_name = func.concat_ws(" ", Employee.first_name, Employee.last_name)
        statement = self.query().join(
            EmployeeJob,
            and_(EmployeeJob.employee_id == Employee.id, shown_on(today)),
        )
        if only_ids is not None:
            statement = statement.where(Employee.id.in_(only_ids))
        if filters.search:
            columns = (
                full_name,
                Employee.name_bn,
                Employee.employee_code,
                Employee.work_email,
                Employee.phone,
            )
            matches = [
                column.icontains(filters.search.strip(), autoescape=True)
                for column in columns
            ]
            if number_indexes:
                nid, passport = number_indexes
                matches += [Employee.nid_index == nid]
                matches += [Employee.passport_index == passport]
            statement = statement.where(or_(*matches))
        for name in ("department_id", "branch_id", "legal_entity_id"):
            if (value := getattr(filters, name)) is not None:
                statement = statement.where(getattr(EmployeeJob, name) == value)
        if filters.employment_type:
            statement = statement.where(
                EmployeeJob.employment_type == filters.employment_type
            )
        if filters.status:
            statement = statement.where(Employee.status == filters.status)
        order = sort_by(
            filters.sort,
            {
                "name": func.lower(full_name),
                "employee_code": Employee.employee_code,
                "join_date": Employee.join_date,
            },
        )
        return statement.order_by(order, Employee.id)


class JobRepository(BaseRepository[EmployeeJob]):
    model = EmployeeJob

    async def of_employee(self, employee_id: UUID) -> list[EmployeeJob]:
        """The oldest first, as job_history_rules expects."""
        return await self.all(
            self.query()
            .where(EmployeeJob.employee_id == employee_id)
            .order_by(EmployeeJob.effective_from)
        )

    async def shown(
        self, today: date, employee_ids: Iterable[UUID] | None = None
    ) -> dict[UUID, EmployeeJob]:
        """Today's job of each employee, or the first one of who has yet to join."""
        statement = self.query().where(shown_on(today))
        if employee_ids is not None:
            statement = statement.where(EmployeeJob.employee_id.in_(list(employee_ids)))
        return {job.employee_id: job for job in await self.all(statement)}

    async def lines_from(self, day: date) -> list[Line[UUID]]:
        """Who reports to whom, from that day on."""
        rows = await self.session.execute(
            select(
                EmployeeJob.employee_id,
                EmployeeJob.manager_employee_id,
                EmployeeJob.effective_from,
                EmployeeJob.effective_to,
            ).where(
                EmployeeJob.tenant_id == current_tenant_id(self.session),
                _not_over(day),
            )
        )
        return [Line(*row) for row in rows]

    async def headcount(self, column: str, today: date) -> dict[UUID, int]:
        """How many employees have each record now, or will get it."""
        attribute = getattr(EmployeeJob, column)
        rows = await self.session.execute(
            select(attribute, func.count(EmployeeJob.employee_id.distinct()))
            .where(
                EmployeeJob.tenant_id == current_tenant_id(self.session),
                _not_over(today),
                attribute.is_not(None),
            )
            .group_by(attribute)
        )
        return {key: number for key, number in rows}

    async def count_reports(self, manager_id: UUID) -> int:
        """Everybody who reports, reported or will report to this person."""
        statement = select(func.count(EmployeeJob.employee_id.distinct())).where(
            EmployeeJob.tenant_id == current_tenant_id(self.session),
            EmployeeJob.manager_employee_id == manager_id,
        )
        return await self.session.scalar(statement) or 0


class ContactRepository(BaseRepository[EmergencyContact]):
    model = EmergencyContact

    async def of_employee(self, employee_id: UUID) -> list[EmergencyContact]:
        return await self.all(
            self.query()
            .where(EmergencyContact.employee_id == employee_id)
            .order_by(EmergencyContact.id)
        )


class CustomFieldRepository(BaseRepository[CustomField]):
    model = CustomField

    async def list_all(self) -> list[CustomField]:
        return await self.all(
            self.query().order_by(CustomField.sort, func.lower(CustomField.label))
        )
