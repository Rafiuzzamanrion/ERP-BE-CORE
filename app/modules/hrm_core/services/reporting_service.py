from datetime import date
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import Scope
from app.core.timezone import today
from app.modules.hrm_core.constants import EmployeeStatus, OrgKind
from app.modules.hrm_core.exceptions import ReportingLoopError
from app.modules.hrm_core.repositories.employee_repository import (
    EmployeeRepository,
    JobRepository,
)
from app.modules.hrm_core.schemas.organization_schema import OrgChartNode
from app.modules.hrm_core.services.organization_service import OrganizationService
from app.modules.hrm_core.services.reporting_rules import makes_a_loop, team_of


class ReportingService:
    """Reporting lines, and what follows from them: whose records somebody may see."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.employees = EmployeeRepository(session)
        self.jobs = JobRepository(session)
        self.organization = OrganizationService(session)

    async def visible_to(self, user_id: UUID, scope: Scope) -> set[UUID] | None:
        """The employees in this scope. None means everybody.

        A team includes its leader. Planned changes count from their own day on.
        """
        if scope is Scope.ALL:
            return None
        me = await self.employees.by_user(user_id)
        if me is None:
            return set()
        if scope is Scope.OWN:
            return {me.id}
        jobs = await self.jobs.shown(today())
        return team_of(me.id, {k: job.manager_employee_id for k, job in jobs.items()})

    async def check_manager(
        self,
        employee_id: UUID,
        manager_id: UUID | None,
        start: date,
        end: date | None,
        field: str = "manager_employee_id",
    ) -> None:
        if manager_id and makes_a_loop(
            await self.jobs.lines_from(start), employee_id, manager_id, start, end
        ):
            raise ReportingLoopError(field)

    async def org_chart(self) -> list[OrgChartNode]:
        jobs = await self.jobs.shown(today())
        people = {
            person.id: person
            for person in await self.employees.all()
            if person.status is not EmployeeStatus.SEPARATED
        }
        names = {}
        for kind, column in (
            (OrgKind.DESIGNATION, "designation_id"),
            (OrgKind.DEPARTMENT, "department_id"),
        ):
            names[kind] = await self.organization.repository(kind).many(
                getattr(job, column) for job in jobs.values()
            )
        nodes = []
        for person in sorted(people.values(), key=lambda p: p.name.lower()):
            job = jobs[person.id]
            manager = job.manager_employee_id
            nodes.append(
                OrgChartNode(
                    id=person.id,
                    manager_id=manager if manager in people else None,
                    name=person.name,
                    employee_code=person.employee_code,
                    photo_url=person.photo_url,
                    designation=names[OrgKind.DESIGNATION][job.designation_id].name,
                    department=names[OrgKind.DEPARTMENT][job.department_id].name,
                )
            )
        return nodes
