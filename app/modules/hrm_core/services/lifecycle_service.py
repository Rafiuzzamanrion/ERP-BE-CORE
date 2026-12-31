from collections.abc import Iterable
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import transaction
from app.core.events import publish_event
from app.core.exceptions import AppException, FieldsError, NotFoundError
from app.core.logger import create_logger
from app.core.permissions import Scope
from app.core.tenancy import current_tenant_id
from app.core.timezone import add_months, to_timezone, today, utcnow
from app.modules.approvals.registry import Context, Fact
from app.modules.approvals.services.approval_service import ApprovalService
from app.modules.audit.services.audit_service import AuditService
from app.modules.hrm_core.constants import (
    DUE_SOON_DAYS,
    LIFECYCLE_MANAGE,
    LIFECYCLE_READ,
    LIFECYCLE_REQUEST,
    DueKind,
    EmployeeStatus,
    EmploymentType,
    JobReason,
    LifecycleStatus,
    LifecycleType,
)
from app.modules.hrm_core.events import LIFECYCLE_APPLIED
from app.modules.hrm_core.exceptions import (
    EmployeeNotFoundError,
    LifecycleClosedError,
    LifecyclePendingError,
)
from app.modules.hrm_core.models.employee_model import Employee
from app.modules.hrm_core.models.lifecycle_model import LifecycleAction
from app.modules.hrm_core.repositories.document_repository import DocumentRepository
from app.modules.hrm_core.repositories.employee_repository import (
    EmployeeRepository,
    JobRepository,
)
from app.modules.hrm_core.repositories.lifecycle_repository import (
    OPEN,
    LifecycleRepository,
)
from app.modules.hrm_core.repositories.organization_repository import (
    SettingsRepository,
)
from app.modules.hrm_core.schemas.common_schema import PersonRef
from app.modules.hrm_core.schemas.lifecycle_schema import (
    ChangePublic,
    Changes,
    DuePublic,
    DueQuery,
    LifecycleCreate,
    LifecyclePublic,
    LifecycleQuery,
)
from app.modules.hrm_core.services import lifecycle_rules as rules
from app.modules.hrm_core.services.job_service import REFS, JobService
from app.modules.hrm_core.services.organization_service import OrganizationService
from app.modules.hrm_core.services.reporting_service import ReportingService
from app.modules.notifications.services.notification_service import NotificationService
from app.modules.rbac.schemas.role_schema import Access
from app.modules.users.services.membership_service import MembershipService
from app.modules.users.services.user_service import UserService

logger = create_logger("hrm")

SUBJECT_PREFIX = "hrm.lifecycle."
NAMES = {
    LifecycleType.CONFIRMATION: "Confirmation",
    LifecycleType.PROBATION_EXTENSION: "Longer probation",
    LifecycleType.PROMOTION: "Promotion",
    LifecycleType.TRANSFER: "Transfer",
    LifecycleType.GRADE_CHANGE: "Grade change",
    LifecycleType.EMPLOYMENT_TYPE_CHANGE: "Employment type change",
    LifecycleType.CONTRACT_RENEWAL: "Contract renewal",
}
# Which action settles what is due.
SETTLES = {
    DueKind.CONFIRMATION: (
        LifecycleType.CONFIRMATION,
        LifecycleType.PROBATION_EXTENSION,
    ),
    DueKind.CONTRACT: (
        LifecycleType.CONTRACT_RENEWAL,
        LifecycleType.EMPLOYMENT_TYPE_CHANGE,
    ),
}


def due_dates(employee: Employee, until: date) -> list[tuple[DueKind, date]]:
    """What ends for this employee by that day."""
    found = []
    if employee.status is EmployeeStatus.PROBATION and employee.probation_end_date:
        found.append((DueKind.CONFIRMATION, employee.probation_end_date))
    if employee.contract_end_date:
        found.append((DueKind.CONTRACT, employee.contract_end_date))
    return [(kind, day) for kind, day in found if day <= until]


def _stored(values: dict) -> dict:
    return {
        name: None if value is None else str(value) for name, value in values.items()
    }


class LifecycleService:
    """Promotions, transfers and the like: asked for, approved, and then applied."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.actions = LifecycleRepository(session)
        self.employees = EmployeeRepository(session)
        self.job_rows = JobRepository(session)
        self.documents = DocumentRepository(session)
        self.settings = SettingsRepository(session)
        self.jobs = JobService(session)
        self.reporting = ReportingService(session)
        self.organization = OrganizationService(session)
        self.approvals = ApprovalService(session)
        self.members = MembershipService(session)
        self.users = UserService(session)
        self.notifications = NotificationService(session)
        self.audit = AuditService(session)

    # --- Asking --------------------------------------------------------------------

    async def create(
        self, employee_id: UUID, data: LifecycleCreate, user_id: UUID, access: Access
    ) -> LifecyclePublic:
        employee = await self._get_requestable(employee_id, user_id, access)
        changes = data.changes.model_dump(exclude_unset=True)
        async with transaction(self.session):
            settings = await self.settings.lock()
            await self.session.refresh(employee)
            if await self.actions.has_open(employee_id, data.type):
                raise LifecyclePendingError
            values = await self.jobs.values_on(employee_id, data.effective_from)
            values |= {name: getattr(employee, name) for name in rules.EMPLOYEE_FIELDS}
            if data.type is LifecycleType.CONFIRMATION and (
                values["employment_type"] == EmploymentType.PROBATION
            ):
                changes.setdefault("employment_type", EmploymentType.PERMANENT)
            errors = rules.check(
                data.type,
                data.effective_from,
                changes,
                rules.Current(
                    status=employee.status,
                    join_date=employee.join_date,
                    last_probation_day=add_months(
                        employee.join_date,
                        settings.probation_months + settings.probation_extension_months,
                    ),
                    values=values,
                ),
            )
            if errors:
                top = ("type", "effective_from")
                raise FieldsError(
                    {k if k in top else f"changes.{k}": v for k, v in errors.items()}
                )
            changes = rules.real_changes(changes, values)
            await self._check_document(employee_id, data.document_id)
            await self.jobs.check(
                employee_id, data.effective_from, self._job_changes(changes)
            )
            action = await self.actions.add(
                LifecycleAction(
                    employee_id=employee_id,
                    type=data.type,
                    effective_from=data.effective_from,
                    changes=_stored(changes),
                    previous=_stored({name: values[name] for name in changes}),
                    reason=data.reason,
                    note=data.note,
                    document_id=data.document_id,
                    status=LifecycleStatus.DRAFT,
                    created_by=user_id,
                )
            )
            request = await self.approvals.submit(
                SUBJECT_PREFIX + data.type,
                action.id,
                Context(
                    employee_id=employee_id,
                    department_id=values["department_id"],
                    branch_id=values["branch_id"],
                    legal_entity_id=values["legal_entity_id"],
                ),
                f"{NAMES[data.type]} of {employee.name} ({employee.employee_code})",
            )
            action.approval_request_id = request.id
            action.status = LifecycleStatus.PENDING_APPROVAL
            await self.session.flush()
            await self.audit.record(
                "hrm.lifecycle.request",
                "employee",
                employee_id,
                after={"type": data.type, "effective_from": data.effective_from},
            )
        return (await self._present([action], user_id, access))[0]

    async def cancel(self, action_id: UUID, user_id: UUID, access: Access) -> None:
        only = await self.reporting.visible_to(
            user_id, access.permissions[LIFECYCLE_READ]
        )
        async with transaction(self.session):
            action = await self.actions.get(action_id, for_update=True)
            if action is None or (only is not None and action.employee_id not in only):
                raise NotFoundError
            if not self._may_cancel(action, user_id, access):
                raise LifecycleClosedError
            action.status = LifecycleStatus.CANCELLED
            await self.approvals.cancel(SUBJECT_PREFIX + action.type, action.id)
            await self._record("cancel", action)

    # --- After the decision --------------------------------------------------------

    async def close(self, action_id: UUID, status: LifecycleStatus) -> bool:
        """What the approvers decided. False if the action is closed already."""
        async with transaction(self.session):
            action = await self.actions.get(action_id, for_update=True)
            if action is None or action.status is not LifecycleStatus.PENDING_APPROVAL:
                return False
            action.status = status
        return True

    async def apply_due(self) -> int:
        """For the current tenant. A second run finds nothing left to do."""
        return sum(
            [await self.apply(key) for key in await self.actions.due_ids(today())]
        )

    async def apply(self, action_id: UUID) -> bool:
        """Do it, if it is approved and its day has come."""
        try:
            async with transaction(self.session):
                await self.settings.lock()
                action = await self.actions.get(action_id, for_update=True)
                if (
                    action is None
                    or action.status is not LifecycleStatus.APPROVED
                    or action.effective_from > today()
                ):
                    return False
                await self._apply(action)
        except AppException as exc:
            await self._report_problem(action_id, exc.code)
            return False
        return True

    async def _apply(self, action: LifecycleAction) -> None:
        # Back to ids and dates.
        changes = Changes(**action.changes).model_dump(exclude_unset=True)
        row = await self.jobs.apply(
            action.employee_id,
            action.effective_from,
            self._job_changes(changes),
            reason=JobReason(action.type),
            note=action.reason,
            created_by=action.created_by,
        )
        employee = await self.employees.get(action.employee_id, for_update=True)
        new = rules.employee_changes(action.type, changes)
        before = {name: getattr(employee, name) for name in new}
        for name, value in new.items():
            setattr(employee, name, value)
        action.status = LifecycleStatus.APPLIED
        action.applied_job_history_id = row.id
        action.applied_at = utcnow()
        action.problem = None
        await self.session.flush()
        facts = (await self._facts([action]))[action.id]
        await self.audit.record(
            "hrm.lifecycle.apply",
            "employee",
            action.employee_id,
            before=before | {fact.key: fact.before for fact in facts},
            after=new
            | {fact.key: fact.value for fact in facts}
            | {"type": action.type, "effective_from": action.effective_from},
        )
        publish_event(
            self.session,
            LIFECYCLE_APPLIED,
            {
                "employee_id": str(action.employee_id),
                "action_id": str(action.id),
                "type": action.type.value,
                "job_id": str(row.id),
            },
            current_tenant_id(self.session),
        )

    async def _report_problem(self, action_id: UUID, code: str) -> None:
        """It stays approved and is tried again each night. HR hears of it once."""
        async with transaction(self.session):
            action = await self.actions.get(action_id, for_update=True)
            is_new, action.problem = action.problem != code, code
            if not is_new:
                return
            logger.warning("lifecycle_not_applied", action_id=str(action_id), code=code)
            employee = await self.employees.get(action.employee_id)
            for user_id in await self.members.active_users_with(LIFECYCLE_MANAGE):
                await self.notifications.notify(
                    user_id,
                    type="hrm.lifecycle.problem",
                    title=f"{NAMES[action.type]} of {employee.name} was not applied",
                    body="Something it needs has changed. Cancel it and ask again.",
                    data={"employee_id": str(employee.id)},
                )

    # --- Reading -------------------------------------------------------------------

    async def list_page(
        self, query: LifecycleQuery, user_id: UUID, access: Access
    ) -> tuple[list[LifecyclePublic], int]:
        only = await self.reporting.visible_to(
            user_id, access.permissions[LIFECYCLE_READ]
        )
        rows, total = await self.actions.list_page(query, today(), only)
        return await self._present(rows, user_id, access), total

    async def of_employee(
        self, employee: Employee, user_id: UUID, access: Access
    ) -> list[LifecyclePublic]:
        """The newest first."""
        rows = await self.actions.of_employee(employee.id)
        return await self._present(rows, user_id, access)

    async def list_due(
        self, query: DueQuery, user_id: UUID, access: Access
    ) -> tuple[list[DuePublic], int]:
        """The most urgent first. Few enough to sort here."""
        only = await self.reporting.visible_to(
            user_id, access.permissions[LIFECYCLE_READ]
        )
        day = today()
        until = day + timedelta(days=DUE_SOON_DAYS)
        people = await self.actions.employees_with_end(until, day, query, only)
        found = sorted(
            (
                (due_on, person.name.lower(), kind, person)
                for person in people
                for kind, due_on in due_dates(person, until)
                if query.kind in (None, kind)
            ),
            key=lambda item: item[:3],
        )
        page = found[query.offset : query.offset + query.limit]
        ids = {person.id for *_, person in page}
        jobs = await self.jobs.shown(ids)
        open_types = await self.actions.open_types(ids)
        return [
            DuePublic(
                employee=PersonRef.model_validate(person),
                kind=kind,
                due_on=due_on,
                days_left=(due_on - day).days,
                department=jobs[person.id].department.name,
                is_requested=any((person.id, t) in open_types for t in SETTLES[kind]),
            )
            for due_on, _, kind, person in page
        ], len(found)

    async def facts(self, action_id: UUID) -> list[Fact]:
        """What the approvers see."""
        action = await self.actions.get(action_id)
        if action is None:
            return []
        employee = await self.employees.get(action.employee_id)
        return [
            Fact("employee", f"{employee.name} ({employee.employee_code})"),
            Fact("effective_from", action.effective_from, kind="date"),
            *(await self._facts([action]))[action.id],
            Fact("reason", action.reason),
            *([Fact("note", action.note)] if action.note else []),
        ]

    # --- Helpers -------------------------------------------------------------------

    async def _get_requestable(
        self, employee_id: UUID, user_id: UUID, access: Access
    ) -> Employee:
        """Leading a team does not let anybody ask for themselves."""
        scope = access.permissions[LIFECYCLE_REQUEST]
        only = await self.reporting.visible_to(user_id, scope)
        employee = await self.employees.get(employee_id)
        if (
            employee is None
            or (only is not None and employee_id not in only)
            or (scope is not Scope.ALL and employee.user_id == user_id)
        ):
            raise EmployeeNotFoundError
        return employee

    async def _check_document(
        self, employee_id: UUID, document_id: UUID | None
    ) -> None:
        if document_id is None:
            return
        document = await self.documents.get(document_id)
        if document is None or document.employee_id != employee_id:
            raise FieldsError({"document_id": "Choose another one"})

    @staticmethod
    def _job_changes(changes: dict) -> dict:
        return {k: v for k, v in changes.items() if k not in rules.EMPLOYEE_FIELDS}

    @staticmethod
    def _may_cancel(action: LifecycleAction, user_id: UUID, access: Access) -> bool:
        return action.status in OPEN and (
            action.created_by == user_id or LIFECYCLE_MANAGE in access.permissions
        )

    async def _record(self, what: str, action: LifecycleAction) -> None:
        await self.audit.record(
            f"hrm.lifecycle.{what}",
            "employee",
            action.employee_id,
            after={"type": action.type, "effective_from": action.effective_from},
        )

    async def _facts(self, actions: Iterable[LifecycleAction]) -> dict[UUID, list]:
        """Names instead of ids, before and after."""
        actions = list(actions)
        names: dict[str, dict[UUID, str]] = {}
        for column in (*REFS, "manager_employee_id"):
            ids = {
                UUID(value)
                for action in actions
                for side in (action.previous, action.changes)
                if (value := side.get(column))
            }
            repository = (
                self.organization.repository(REFS[column][1])
                if column in REFS
                else self.employees
            )
            found = await repository.many(ids)
            names[column] = {key: row.name for key, row in found.items()}

        def read(column: str, value: str | None) -> str | date | None:
            if value is None:
                return None
            if column in names:
                return names[column].get(UUID(value))
            if column in rules.EMPLOYEE_FIELDS:
                return date.fromisoformat(value)
            return value

        def kind_of(column: str) -> str:
            if column in rules.EMPLOYEE_FIELDS:
                return "date"
            return "employment_type" if column == "employment_type" else "text"

        return {
            action.id: [
                Fact(
                    key=column.removesuffix("_id").replace(
                        "manager_employee", "manager"
                    ),
                    value=read(column, value),
                    before=read(column, action.previous.get(column)),
                    kind=kind_of(column),
                )
                for column, value in action.changes.items()
            ]
            for action in actions
        }

    async def _present(
        self, actions: list[LifecycleAction], user_id: UUID, access: Access
    ) -> list[LifecyclePublic]:
        people = await self.employees.many(action.employee_id for action in actions)
        creators = await self.users.get_many({action.created_by for action in actions})
        facts = await self._facts(actions)
        is_own = access.permissions.get(LIFECYCLE_READ) is Scope.OWN
        plain = LifecyclePublic.model_fields.keys() & set(
            LifecycleAction.__table__.columns.keys()
        ) - {"changes", "created_by", "note"}
        return [
            LifecyclePublic(
                **{name: getattr(action, name) for name in plain},
                employee=PersonRef.model_validate(people[action.employee_id]),
                changes=[ChangePublic.model_validate(f) for f in facts[action.id]],
                # The note is between HR and the approvers.
                note="" if is_own else action.note,
                is_back_dated=action.effective_from
                < to_timezone(action.created_at).date(),
                created_by=creator.name
                if (creator := creators.get(action.created_by))
                else None,
                can_cancel=self._may_cancel(action, user_id, access),
            )
            for action in actions
        ]
