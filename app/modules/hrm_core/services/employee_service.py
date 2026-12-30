import asyncio
from collections.abc import Iterable
from uuid import UUID, uuid7

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import blind_index
from app.core.csv import build_csv
from app.core.database import transaction
from app.core.events import publish_event
from app.core.exceptions import ForbiddenError, NotFoundError
from app.core.permissions import Scope
from app.core.tenancy import current_tenant_id
from app.core.timezone import today, utcnow
from app.integrations.storage.cloudinary import StoredImage
from app.integrations.storage.images import swap_image
from app.modules.audit.services.audit_service import AuditService
from app.modules.hrm_core.constants import (
    EMPLOYEE_READ,
    EMPLOYEE_UPDATE,
    EXPORT_LIMIT,
    SENSITIVE_READ,
)
from app.modules.hrm_core.events import EMPLOYEE_CREATED, EMPLOYEE_UPDATED
from app.modules.hrm_core.exceptions import (
    AlreadyExistsError,
    CustomFieldError,
    EmployeeNotDeletableError,
    EmployeeNotFoundError,
    FieldsError,
    InUseError,
    InvalidReferenceError,
)
from app.modules.hrm_core.models.employee_model import EmergencyContact, Employee
from app.modules.hrm_core.repositories.document_repository import DocumentRepository
from app.modules.hrm_core.repositories.employee_repository import (
    ContactRepository,
    EmployeeRepository,
    JobRepository,
)
from app.modules.hrm_core.repositories.organization_repository import (
    DepartmentRepository,
    SettingsRepository,
)
from app.modules.hrm_core.schemas.common_schema import Address
from app.modules.hrm_core.schemas.employee_schema import (
    ContactInput,
    EmployeeCreate,
    EmployeeExportQuery,
    EmployeeFilter,
    EmployeeListItem,
    EmployeeListQuery,
    EmployeePublic,
    EmployeeUpdate,
)
from app.modules.hrm_core.services import archive_rules, custom_field_rules
from app.modules.hrm_core.services.job_service import JobService
from app.modules.hrm_core.services.personal_number_rules import mask, squeeze
from app.modules.hrm_core.services.reporting_service import ReportingService
from app.modules.hrm_core.services.settings_service import HrmSettingsService
from app.modules.rbac.schemas.role_schema import Access
from app.modules.users.services.membership_service import MembershipService

# The personal number, the kind of its blind index, and the column of the index.
INDEXED = {"nid": "nid_index", "passport_number": "passport_index"}
MASKED = ("nid", "tin", "passport_number")
ADDRESSES = ("present_address", "permanent_address")
# These always have a value: leaving them empty changes nothing.
REQUIRED = ("first_name", "last_name", "join_date", "status")

EXPORT_COLUMNS: dict[str, tuple[str, object]] = {
    "name": ("Name", lambda e: e.name),
    "employee_code": ("Code", lambda e: e.employee_code),
    "work_email": ("Work email", lambda e: e.work_email),
    "phone": ("Phone", lambda e: e.phone),
    "department": ("Department", lambda e: e.job.department.name),
    "designation": ("Designation", lambda e: e.job.designation.name),
    "branch": ("Branch", lambda e: e.job.branch.name),
    "legal_entity": ("Legal entity", lambda e: e.job.legal_entity.name),
    "manager": ("Manager", lambda e: e.job.manager.name if e.job.manager else None),
    "status": ("Status", lambda e: e.status.value),
    "employment_type": ("Employment type", lambda e: e.job.employment_type.value),
    "join_date": ("Joining date", lambda e: e.join_date),
}


class EmployeeService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.employees = EmployeeRepository(session)
        self.contacts = ContactRepository(session)
        self.documents = DocumentRepository(session)
        self.departments = DepartmentRepository(session)
        self.job_rows = JobRepository(session)
        self.jobs = JobService(session)
        self.reporting = ReportingService(session)
        self.settings_rows = SettingsRepository(session)
        self.settings = HrmSettingsService(session)
        self.members = MembershipService(session)
        self.audit = AuditService(session)

    # --- Who may see whom ----------------------------------------------------------

    async def get_visible(
        self, employee_id: UUID, user_id: UUID, scope: Scope
    ) -> Employee:
        """Outside the scope an employee does not exist."""
        only = await self.reporting.visible_to(user_id, scope)
        employee = await self.employees.get(employee_id)
        if employee is None or (only is not None and employee_id not in only):
            raise EmployeeNotFoundError
        return employee

    async def get_editable(
        self, employee_id: UUID, user_id: UUID, access: Access
    ) -> Employee:
        """Leading a team does not let anybody edit their own record."""
        scope = access.permissions[EMPLOYEE_UPDATE]
        employee = await self.get_visible(employee_id, user_id, scope)
        if scope is not Scope.ALL and employee.user_id == user_id:
            raise EmployeeNotFoundError
        return employee

    # --- Reading -------------------------------------------------------------------

    async def list_page(
        self, query: EmployeeListQuery, user_id: UUID, access: Access
    ) -> tuple[list[EmployeeListItem], int]:
        statement = await self._filtered(query, user_id, access)
        rows, total = await self.employees.page(statement, query)
        return await self._list_items(rows), total

    async def detail(self, employee: Employee) -> EmployeePublic:
        jobs = await self.jobs.shown([employee.id])
        has_documents = await self.documents.has_any(employee.id)
        fields = EmployeePublic.model_fields.keys() - {"job", "can_delete", *MASKED}
        return EmployeePublic(
            **{name: getattr(employee, name) for name in fields},
            **{name: mask(getattr(employee, name)) for name in MASKED},
            job=jobs[employee.id],
            can_delete=archive_rules.can_delete(
                employee.created_at, utcnow(), has_documents=has_documents
            ),
        )

    async def reveal(self, employee: Employee, field: str) -> str | None:
        async with transaction(self.session):
            await self.audit.record(
                "hrm.employee.reveal", "employee", employee.id, after={"field": field}
            )
        return getattr(employee, field)

    async def export(
        self, query: EmployeeExportQuery, user_id: UUID, access: Access
    ) -> bytes:
        columns = [name.strip() for name in query.columns.split(",")]
        if set(columns) - EXPORT_COLUMNS.keys():
            raise FieldsError({"columns": "Unknown column"})
        statement = await self._filtered(query, user_id, access)
        rows = await self.employees.all(statement.limit(EXPORT_LIMIT + 1))
        if len(rows) > EXPORT_LIMIT:
            raise FieldsError({"columns": "Too many employees. Use a filter"})
        people = await self._list_items(rows)
        async with transaction(self.session):
            await self.audit.record(
                "hrm.employee.export",
                "employee",
                None,
                after={"rows": len(people), "columns": columns},
            )
        chosen = [EXPORT_COLUMNS[name] for name in columns]
        return await asyncio.to_thread(
            build_csv,
            [title for title, _ in chosen],
            [[read(person) for _, read in chosen] for person in people],
        )

    # --- Changing ------------------------------------------------------------------

    async def create(self, data: EmployeeCreate) -> EmployeePublic:
        async with transaction(self.session):
            values = self._stored(
                data.model_dump(exclude={"job", "custom", "contacts"})
            )
            await self._check_account(values["user_id"], None)
            custom = await self._custom(data.custom, {})
            employee = await self.employees.add(
                Employee(
                    id=uuid7(),
                    employee_code=await self.settings.take_code(data.join_date),
                    custom=custom,
                    **values,
                )
            )
            await self.jobs.start(employee.id, data.job, data.join_date)
            for contact in data.contacts:
                await self._add_contact(employee.id, contact)
            await self.audit.record(
                "hrm.employee.create",
                "employee",
                employee.id,
                after={
                    "employee_code": employee.employee_code,
                    "name": employee.name,
                    "join_date": data.join_date,
                },
            )
            self._publish(EMPLOYEE_CREATED, employee)
        return await self.detail(employee)

    async def update(
        self, employee: Employee, data: EmployeeUpdate, access: Access
    ) -> EmployeePublic:
        async with transaction(self.session):
            await self.settings_rows.lock()
            await self.session.refresh(employee)
            values = data.model_dump(exclude_unset=True)
            for name in REQUIRED:
                if name in values and values[name] is None:
                    del values[name]
            if "user_id" in values and values["user_id"] != employee.user_id:
                if access.permissions[EMPLOYEE_UPDATE] is not Scope.ALL:
                    raise ForbiddenError
                await self._check_account(values["user_id"], employee.id)
            if "custom" in values:
                values["custom"] = await self._custom(
                    values["custom"] or {}, employee.custom
                )
            values = self._stored(values)
            before = {name: getattr(employee, name) for name in values}
            changed = {k: v for k, v in values.items() if v != before[k]}
            if "join_date" in changed:
                await self.jobs.move_start(employee.id, changed["join_date"])
            for name, value in changed.items():
                setattr(employee, name, value)
            await self.session.flush()
            fields = sorted(changed.keys() - set(INDEXED.values()))
            if fields:
                await self.audit.record(
                    "hrm.employee.update",
                    "employee",
                    employee.id,
                    before={name: before[name] for name in fields},
                    after={name: changed[name] for name in fields},
                )
                self._publish(EMPLOYEE_UPDATED, employee, fields=fields)
        return await self.detail(employee)

    async def set_photo(
        self, employee: Employee, image: StoredImage | None
    ) -> EmployeePublic:
        async with transaction(self.session):
            before = {"photo_url": employee.photo_url}
            swap_image(self.session, employee, "photo", image)
            await self.audit.record(
                "hrm.employee.update",
                "employee",
                employee.id,
                before=before,
                after={"photo_url": employee.photo_url},
            )
        return await self.detail(employee)

    async def delete(self, employee_id: UUID) -> None:
        """Only for somebody who was added by mistake."""
        async with transaction(self.session):
            await self.settings_rows.lock()
            employee = await self.employees.get(employee_id, for_update=True)
            if employee is None:
                raise EmployeeNotFoundError
            if not archive_rules.can_delete(
                employee.created_at,
                utcnow(),
                has_documents=await self.documents.has_any(employee_id),
            ):
                raise EmployeeNotDeletableError
            usage = {
                "employees": await self.job_rows.count_reports(employee_id),
                "departments": await self.departments.headed_by(employee_id),
            }
            if usage := archive_rules.in_use(usage):
                raise InUseError(usage)
            await self.audit.record(
                "hrm.employee.delete",
                "employee",
                employee_id,
                before={
                    "employee_code": employee.employee_code,
                    "name": employee.name,
                },
            )
            swap_image(self.session, employee, "photo", None)
            await self.employees.delete(employee)

    # --- Emergency contacts --------------------------------------------------------

    async def list_contacts(self, employee: Employee) -> list[EmergencyContact]:
        return await self.contacts.of_employee(employee.id)

    async def add_contact(
        self, employee: Employee, data: ContactInput
    ) -> EmergencyContact:
        async with transaction(self.session):
            contact = await self._add_contact(employee.id, data)
            await self._record_contact("create", employee, None, data.model_dump())
        return contact

    async def update_contact(
        self, employee: Employee, contact_id: UUID, data: ContactInput
    ) -> EmergencyContact:
        async with transaction(self.session):
            contact = await self._get_contact(employee, contact_id)
            values = data.model_dump()
            before = {name: getattr(contact, name) for name in values}
            for name, value in values.items():
                setattr(contact, name, value)
            await self.session.flush()
            if before != values:
                await self._record_contact("update", employee, before, values)
        return contact

    async def delete_contact(self, employee: Employee, contact_id: UUID) -> None:
        async with transaction(self.session):
            contact = await self._get_contact(employee, contact_id)
            before = {
                name: getattr(contact, name) for name in ContactInput.model_fields
            }
            await self.contacts.delete(contact)
            await self._record_contact("delete", employee, before, None)

    async def _add_contact(
        self, employee_id: UUID, data: ContactInput
    ) -> EmergencyContact:
        return await self.contacts.add(
            EmergencyContact(employee_id=employee_id, **data.model_dump())
        )

    async def _get_contact(
        self, employee: Employee, contact_id: UUID
    ) -> EmergencyContact:
        contact = await self.contacts.get(contact_id)
        if contact is None or contact.employee_id != employee.id:
            raise NotFoundError
        return contact

    async def _record_contact(
        self, action: str, employee: Employee, before: dict | None, after: dict | None
    ) -> None:
        await self.audit.record(
            f"hrm.employee.contact.{action}",
            "employee",
            employee.id,
            before=before,
            after=after,
        )

    # --- Helpers -------------------------------------------------------------------

    async def _filtered(self, filters: EmployeeFilter, user_id: UUID, access: Access):
        only = await self.reporting.visible_to(
            user_id, access.permissions[EMPLOYEE_READ]
        )
        indexes = None
        if filters.search and SENSITIVE_READ in access.permissions:
            word, tenant_id = squeeze(filters.search), current_tenant_id(self.session)
            indexes = tuple(blind_index(kind, word, tenant_id) for kind in INDEXED)
        return self.employees.filtered(
            filters, today(), only_ids=only, number_indexes=indexes
        )

    async def _list_items(self, rows: Iterable[Employee]) -> list[EmployeeListItem]:
        rows = list(rows)
        jobs = await self.jobs.shown([row.id for row in rows])
        fields = EmployeeListItem.model_fields.keys() - {"job"}
        return [
            EmployeeListItem(
                **{name: getattr(row, name) for name in fields}, job=jobs[row.id]
            )
            for row in rows
        ]

    def _stored(self, values: dict) -> dict:
        """The values as the table holds them, with the blind indexes."""
        tenant_id = current_tenant_id(self.session)
        for name in ADDRESSES:
            if name in values:
                values[name] = Address.stored(values[name])
        for name, column in INDEXED.items():
            if name in values:
                number = values[name]
                values[column] = number and blind_index(name, number, tenant_id)
        return values

    async def _custom(self, values: dict, current: dict) -> dict:
        clean, errors = custom_field_rules.check(
            values, await self.settings.field_rules(), current
        )
        if errors:
            raise CustomFieldError(errors)
        return clean

    async def _check_account(
        self, user_id: UUID | None, employee_id: UUID | None
    ) -> None:
        if user_id is None:
            return
        if await self.members.find_for_user(user_id) is None:
            raise InvalidReferenceError("user_id")
        other = await self.employees.by_user(user_id)
        if other and other.id != employee_id:
            raise AlreadyExistsError("user_id")

    def _publish(self, event: str, employee: Employee, **payload: object) -> None:
        publish_event(
            self.session,
            event,
            {"employee_id": str(employee.id), **payload},
            current_tenant_id(self.session),
        )
