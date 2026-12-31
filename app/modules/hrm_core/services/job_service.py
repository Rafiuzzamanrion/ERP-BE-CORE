from collections.abc import Iterable
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import get_context
from app.core.database import transaction
from app.core.events import publish_event
from app.core.exceptions import NotFoundError
from app.core.tenancy import current_tenant_id
from app.core.timezone import today
from app.modules.audit.services.audit_service import AuditService
from app.modules.hrm_core.constants import JobReason, OrgKind
from app.modules.hrm_core.events import EMPLOYEE_JOB_CHANGED
from app.modules.hrm_core.exceptions import (
    InvalidJobDateError,
    InvalidReferenceError,
    JobNotPlannedError,
)
from app.modules.hrm_core.models.employee_model import EmployeeJob
from app.modules.hrm_core.repositories.employee_repository import (
    EmployeeRepository,
    JobRepository,
)
from app.modules.hrm_core.repositories.organization_repository import (
    SettingsRepository,
)
from app.modules.hrm_core.schemas.employee_schema import (
    JobChange,
    JobHistoryRow,
    JobInput,
    JobPublic,
)
from app.modules.hrm_core.services import job_history_rules as rules
from app.modules.hrm_core.services import lifecycle_rules
from app.modules.hrm_core.services.organization_service import OrganizationService
from app.modules.hrm_core.services.reporting_service import ReportingService
from app.modules.users.services.user_service import UserService

ONE_DAY = timedelta(days=1)
# The column of a job row, how the answer calls it, and what it points to.
REFS = {
    "legal_entity_id": ("legal_entity", OrgKind.LEGAL_ENTITY),
    "branch_id": ("branch", OrgKind.BRANCH),
    "department_id": ("department", OrgKind.DEPARTMENT),
    "designation_id": ("designation", OrgKind.DESIGNATION),
    "grade_id": ("grade", OrgKind.GRADE),
    "cost_centre_id": ("cost_centre", OrgKind.COST_CENTRE),
}
FIELDS = (*REFS, "manager_employee_id", "employment_type")
_PLAIN = (
    "id",
    "effective_from",
    "effective_to",
    "employment_type",
    "reason",
    "note",
)


class JobService:
    """The dated job history. Whoever calls it has checked who may do so."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.jobs = JobRepository(session)
        self.employees = EmployeeRepository(session)
        self.settings = SettingsRepository(session)
        self.organization = OrganizationService(session)
        self.reporting = ReportingService(session)
        self.users = UserService(session)
        self.audit = AuditService(session)

    # --- Reading -------------------------------------------------------------------

    async def shown(self, employee_ids: Iterable[UUID]) -> dict[UUID, JobPublic]:
        jobs = await self.jobs.shown(today(), employee_ids)
        details = await self._details(list(jobs.values()))
        return {key: JobPublic(**details[job.id]) for key, job in jobs.items()}

    async def history(self, employee_id: UUID) -> list[JobHistoryRow]:
        """The newest first."""
        rows = await self.jobs.of_employee(employee_id)
        people = await self.users.get_many({row.created_by for row in rows})
        details = await self._details(rows)
        day, current = today(), rules.row_on(rows, today())
        return [
            JobHistoryRow(
                **details[row.id],
                state="current"
                if row is current
                else "planned"
                if row.effective_from > day
                else "past",
                can_cancel=row is not rows[0] and row.effective_from > day,
                created_at=row.created_at,
                created_by=person.name
                if (person := people.get(row.created_by))
                else None,
            )
            for row in reversed(rows)
        ]

    # --- Changing ------------------------------------------------------------------

    async def start(
        self,
        employee_id: UUID,
        data: JobInput,
        joined: date,
        *,
        is_checked: bool = False,
    ) -> None:
        """The first row. Errors name the fields below `job`."""
        values = data.model_dump()
        if not is_checked:
            await self._check_refs(None, values, "job.")
            await self.reporting.check_manager(
                employee_id,
                data.manager_employee_id,
                joined,
                None,
                "job.manager_employee_id",
            )
        await self.jobs.add(
            EmployeeJob(
                employee_id=employee_id,
                effective_from=joined,
                reason=JobReason.HIRE,
                created_by=get_context().actor_id,
                **values,
            )
        )

    async def change(self, employee_id: UUID, data: JobChange) -> JobHistoryRow:
        """Correct the past, or plan a change for later."""
        start = data.effective_from
        values = data.model_dump(include=set(FIELDS))
        async with transaction(self.session):
            await self.settings.lock()
            rows = await self.jobs.of_employee(employee_id)
            try:
                place = rules.place(rows, start)
            except rules.BeforeJoining:
                raise InvalidJobDateError(
                    "effective_from", "Choose a day from the joining date on"
                ) from None
            old = place.replaces or place.closes
            end = old.effective_to if place.replaces else place.end
            await self._check_refs(old, values, "")
            await self.reporting.check_manager(
                employee_id, data.manager_employee_id, start, end
            )
            before = {name: getattr(old, name) for name in FIELDS}
            fields = sorted(name for name in FIELDS if before[name] != values[name])
            if place.replaces:
                row = place.replaces
                for name, value in values.items():
                    setattr(row, name, value)
                row.note = data.note
                await self.session.flush()
            else:
                place.closes.effective_to = start - ONE_DAY
                await self.session.flush()
                row = await self.jobs.add(
                    EmployeeJob(
                        employee_id=employee_id,
                        effective_from=start,
                        effective_to=place.end,
                        reason=rules.reason_for(start, today()),
                        note=data.note,
                        created_by=get_context().actor_id,
                        **values,
                    )
                )
            is_planned = start > today()
            await self.audit.record(
                f"hrm.employee.job.{'plan' if is_planned else 'correct'}",
                "employee",
                employee_id,
                before=await self._names(before, fields),
                after=await self._names(values, fields)
                | {"effective_from": start, "note": data.note or None},
            )
            self._publish(employee_id, row, fields)
        return next(r for r in await self.history(employee_id) if r.id == row.id)

    async def check(self, employee_id: UUID, start: date, changes: dict) -> None:
        """Whether `apply` would work today. Errors name the fields below `changes`."""
        await self._prepare(employee_id, start, changes)

    async def values_on(self, employee_id: UUID, day: date) -> dict:
        row = rules.shown_on(await self.jobs.of_employee(employee_id), day)
        return {name: getattr(row, name) for name in FIELDS}

    async def apply(
        self,
        employee_id: UUID,
        start: date,
        changes: dict,
        *,
        reason: JobReason,
        note: str,
        created_by: UUID | None,
    ) -> EmployeeJob:
        """Write what a lifecycle action changes. Its service writes the audit entry.

        Planned rows after it get the new values too, unless they changed that field
        themselves.
        """
        async with transaction(self.session):
            await self.settings.lock()
            place, old, values, carried = await self._prepare(
                employee_id, start, changes
            )
            for field, rows in carried.items():
                for row in rows:
                    setattr(row, field, values[field])
            if place.replaces:
                row = place.replaces
                for name, value in values.items():
                    setattr(row, name, value)
                if row.reason is not JobReason.HIRE:
                    row.reason = reason
                row.note = note
                await self.session.flush()
            else:
                old.effective_to = start - ONE_DAY
                await self.session.flush()
                row = await self.jobs.add(
                    EmployeeJob(
                        employee_id=employee_id,
                        effective_from=start,
                        effective_to=place.end,
                        reason=reason,
                        note=note,
                        created_by=created_by,
                        **values,
                    )
                )
            self._publish(employee_id, row, sorted(changes))
        return row

    async def cancel(self, employee_id: UUID, job_id: UUID) -> None:
        async with transaction(self.session):
            await self.settings.lock()
            rows = await self.jobs.of_employee(employee_id)
            row = next((row for row in rows if row.id == job_id), None)
            if row is None:
                raise NotFoundError
            try:
                previous = rules.before_cancelled(rows, row, today())
            except rules.NotPlanned:
                raise JobNotPlannedError from None
            # The earlier manager comes back for the days of the cancelled row.
            await self.reporting.check_manager(
                employee_id,
                previous.manager_employee_id,
                row.effective_from,
                row.effective_to,
            )
            end, fields = (
                row.effective_to,
                sorted(
                    name
                    for name in FIELDS
                    if getattr(row, name) != getattr(previous, name)
                ),
            )
            self._publish(employee_id, row, fields)
            await self.audit.record(
                "hrm.employee.job.cancel",
                "employee",
                employee_id,
                before={"effective_from": row.effective_from}
                | await self._names({n: getattr(row, n) for n in fields}, fields),
            )
            await self.jobs.delete(row)
            previous.effective_to = end
            await self.session.flush()

    async def move_start(self, employee_id: UUID, joined: date) -> None:
        """The first row starts on the day somebody joins."""
        rows = await self.jobs.of_employee(employee_id)
        if not rules.can_join_on(rows, joined):
            raise InvalidJobDateError(
                "join_date", "The next row of the job history starts before this day"
            )
        first = rows[0]
        await self.reporting.check_manager(
            employee_id,
            first.manager_employee_id,
            joined,
            first.effective_to,
            "join_date",
        )
        first.effective_from = joined
        await self.session.flush()

    # --- Helpers -------------------------------------------------------------------

    async def _prepare(self, employee_id: UUID, start: date, changes: dict) -> tuple:
        """Where the new row goes, the row it follows, its values, and which planned
        rows get them too."""
        rows = await self.jobs.of_employee(employee_id)
        try:
            place = rules.place(rows, start)
        except rules.BeforeJoining:
            raise InvalidJobDateError(
                "effective_from", "Choose a day from the joining date on"
            ) from None
        old = place.replaces or place.closes
        values = {name: getattr(old, name) for name in FIELDS} | changes
        later = rows[rows.index(old) + 1 :]
        carried = {
            name: lifecycle_rules.carried(later, name, getattr(old, name))
            for name in changes
        }
        await self._check_refs(old, values, "changes.")
        if "manager_employee_id" in changes:
            last = (carried["manager_employee_id"] or [old])[-1]
            await self.reporting.check_manager(
                employee_id,
                values["manager_employee_id"],
                start,
                last.effective_to,
                "changes.manager_employee_id",
            )
        return place, old, values, carried

    async def _check_refs(
        self, old: EmployeeJob | None, values: dict, prefix: str
    ) -> None:
        found = {}
        for column, (_, kind) in REFS.items():
            if values[column] is None:
                continue
            target = await self.organization.repository(kind).get(values[column])
            # What somebody has already may have been archived since.
            is_kept = old is not None and getattr(old, column) == values[column]
            if target is None or (target.archived_at and not is_kept):
                raise InvalidReferenceError(prefix + column)
            found[column] = target
        if found["branch_id"].legal_entity_id != values["legal_entity_id"]:
            raise InvalidReferenceError(f"{prefix}branch_id")
        manager = values["manager_employee_id"]
        if manager and await self.employees.get(manager) is None:
            raise InvalidReferenceError(f"{prefix}manager_employee_id")

    def _publish(self, employee_id: UUID, row: EmployeeJob, fields: list[str]) -> None:
        publish_event(
            self.session,
            EMPLOYEE_JOB_CHANGED,
            {
                "employee_id": str(employee_id),
                "job_id": str(row.id),
                "effective_from": str(row.effective_from),
                "fields": fields,
            },
            current_tenant_id(self.session),
        )

    async def _names(self, values: dict, fields: list[str]) -> dict:
        """For the audit log: names instead of ids."""
        result = {}
        for field in fields:
            value = values[field]
            if field in REFS:
                name, kind = REFS[field]
                target = value and await self.organization.repository(kind).get(value)
                result[name] = target.name if target else None
            elif field == "manager_employee_id":
                manager = value and await self.employees.get(value)
                result["manager"] = manager.employee_code if manager else None
            else:
                result[field] = value
        return result

    async def _details(self, jobs: list[EmployeeJob]) -> dict[UUID, dict]:
        found = {}
        for column, (name, kind) in REFS.items():
            repository = self.organization.repository(kind)
            found[name] = (
                column,
                await repository.many(getattr(job, column) for job in jobs),
            )
        found["manager"] = (
            "manager_employee_id",
            await self.employees.many(job.manager_employee_id for job in jobs),
        )
        return {
            job.id: {name: getattr(job, name) for name in _PLAIN}
            | {
                name: records.get(getattr(job, column))
                for name, (column, records) in found.items()
            }
            for job in jobs
        }
