import asyncio
from collections.abc import Iterable
from datetime import timedelta
from hashlib import sha256
from typing import IO
from uuid import UUID, uuid7

from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings as app_settings
from app.core.context import get_context
from app.core.crypto import blind_index
from app.core.database import transaction
from app.core.excel import InvalidSheetError, build_xlsx, read_table
from app.core.exceptions import AppException, ForbiddenError, NotFoundError
from app.core.logger import create_logger
from app.core.queue import enqueue_job
from app.core.socket import emit_to_user
from app.core.tenancy import current_tenant_id
from app.core.timezone import today, utcnow
from app.integrations.storage import b2
from app.modules.audit.services.audit_service import AuditService
from app.modules.hrm_core.constants import SENSITIVE_READ, ImportStatus, OrgKind
from app.modules.hrm_core.exceptions import (
    ImportCheckOldError,
    ImportClosedError,
    ImportColumnsError,
    ImportFileChangedError,
    ImportFileGoneError,
    ImportFileTooLargeError,
    ImportRowsChangedError,
    ImportTooManyRowsError,
    InvalidImportFileError,
    NothingToImportError,
)
from app.modules.hrm_core.models.import_model import EmployeeImport
from app.modules.hrm_core.repositories.employee_repository import (
    CustomFieldRepository,
    EmployeeRepository,
)
from app.modules.hrm_core.repositories.import_repository import ImportRepository
from app.modules.hrm_core.repositories.organization_repository import (
    SettingsRepository,
)
from app.modules.hrm_core.schemas.import_schema import (
    ImportPublic,
    ImportRow,
    ImportRowsQuery,
)
from app.modules.hrm_core.services import import_rules as rules
from app.modules.hrm_core.services.document_rules import file_name
from app.modules.hrm_core.services.employee_service import EmployeeService
from app.modules.hrm_core.services.import_columns import Column, all_columns
from app.modules.hrm_core.services.import_template import SHEET, Codes, build_template
from app.modules.hrm_core.services.organization_service import OrganizationService
from app.modules.hrm_core.services.settings_service import HrmSettingsService
from app.modules.rbac.schemas.role_schema import Access
from app.modules.users.services.user_service import UserService

logger = create_logger("hrm")

# A check older than this may no longer be true.
CHECK_LASTS = timedelta(minutes=30)
# Longer than the job may run, so the worker must have died.
STUCK_AFTER = timedelta(hours=1)
PROGRESS_EVERY = 20
PROGRESS_EVENT = "hrm.import.progress"
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
_KINDS = {
    "branch": OrgKind.BRANCH,
    "department": OrgKind.DEPARTMENT,
    "designation": OrgKind.DESIGNATION,
    "grade": OrgKind.GRADE,
    "cost_centre": OrgKind.COST_CENTRE,
}


class ImportService:
    """Employees from a file: always checked first, and then all rows or none."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.imports = ImportRepository(session)
        self.employees = EmployeeRepository(session)
        self.fields = CustomFieldRepository(session)
        self.settings = SettingsRepository(session)
        self.hrm_settings = HrmSettingsService(session)
        self.organization = OrganizationService(session)
        self.people = EmployeeService(session)
        self.users = UserService(session)
        self.audit = AuditService(session)

    # --- Reading -------------------------------------------------------------------

    async def template(self) -> IO[bytes]:
        units = await self._units()
        codes = {
            key: Codes([(getattr(u, "code", u.name), self._title(u)) for u in rows])
            for key, rows in units.items()
        }
        return await asyncio.to_thread(build_template, await self._columns(), codes)

    async def list_page(self, query) -> tuple[list[ImportPublic], int]:
        rows, total = await self.imports.list_page(query)
        return await self._present(rows), total

    async def read(self, import_id: UUID) -> ImportPublic:
        return (await self._present([await self._get(import_id)]))[0]

    async def rows(
        self, import_id: UUID, query: ImportRowsQuery
    ) -> tuple[list[ImportRow], int]:
        """Only the rows that have a message."""
        found = [
            ImportRow.model_validate(row)
            for row in (await self._get(import_id)).result
            if query.level is None
            or any(m["level"] == query.level for m in row["messages"])
        ]
        return found[query.offset : query.offset + query.limit], len(found)

    async def error_file(self, import_id: UUID, access: Access) -> IO[bytes]:
        """The rows with errors as they were, to correct them and upload them again."""
        row = await self._get(import_id)
        # It shows personal numbers in full.
        if (
            row.created_by != get_context().actor_id
            and SENSITIVE_READ not in access.permissions
        ):
            raise ForbiddenError
        table = await self._table(await self._download(row))
        errors = {
            item["row"]: [m for m in item["messages"] if m["level"] == "error"]
            for item in row.result
        }
        labels = {c.key: c.label for c in await self._columns()}
        columns = (await self._headings(table)).columns
        kept = [place for place, column in enumerate(columns) if column]
        lines = [
            [
                *(cells[place] if place < len(cells) else None for place in kept),
                "; ".join(
                    f"{labels.get(m['column'], m['column'])}: {m['message']}"
                    for m in errors[number]
                ),
            ]
            for number, cells in table[1:]
            if errors.get(number)
        ]
        headings = {columns[place].heading: 20 for place in kept}
        async with transaction(self.session):
            await self._record("download_errors", row)
        return await asyncio.to_thread(
            build_xlsx, SHEET, headings | {rules.ERRORS_HEADING: 60}, lines
        )

    # --- Checking ------------------------------------------------------------------

    async def upload(self, file: UploadFile) -> ImportPublic:
        content = await file.read(app_settings.IMPORT_MAX_BYTES + 1)
        if len(content) > app_settings.IMPORT_MAX_BYTES:
            raise ImportFileTooLargeError
        # Nothing is kept of a file that cannot be read.
        table = await self._table(content)
        await self._headings(table)
        extension = "xlsx" if content.startswith(b"PK") else "csv"
        import_id = uuid7()
        key = (
            f"tenants/{current_tenant_id(self.session)}/imports/{import_id}.{extension}"
        )
        await b2.upload_file(
            key, content, XLSX_TYPE if extension == "xlsx" else "text/csv"
        )
        try:
            async with transaction(self.session):
                row = await self.imports.add(
                    EmployeeImport(
                        id=import_id,
                        storage_key=key,
                        file_name=file_name(file.filename or "employees", extension),
                        sha256=sha256(content).hexdigest(),
                        created_by=get_context().actor_id,
                    )
                )
                await self._save_check(row, await self._check(table))
                await self._record(
                    "upload", row, file_name=row.file_name, rows=row.total_rows
                )
        except BaseException:
            await b2.delete_file(key)
            raise
        return await self.read(import_id)

    async def check_again(self, import_id: UUID) -> ImportPublic:
        row = await self._get(import_id)
        table = await self._table(await self._download(row))
        async with transaction(self.session):
            row = await self.imports.get(import_id, for_update=True)
            self._refuse_closed(row)
            await self._save_check(row, await self._check(table))
        return await self.read(import_id)

    async def start(self, import_id: UUID) -> ImportPublic:
        async with transaction(self.session):
            row = await self.imports.get(import_id, for_update=True)
            if row is None:
                raise NotFoundError
            self._refuse_closed(row)
            if row.storage_key is None:
                raise ImportFileGoneError
            if not row.valid_rows:
                raise NothingToImportError
            if not self._is_fresh(row):
                raise ImportCheckOldError
            row.status = ImportStatus.IMPORTING
            row.started_at, row.problem = utcnow(), None
        await enqueue_job(
            "import_employees",
            str(current_tenant_id(self.session)),
            str(import_id),
            str(get_context().actor_id),
        )
        return await self.read(import_id)

    # --- Importing, in the worker ----------------------------------------------------

    async def run(self, import_id: UUID, user_id: UUID) -> int:
        """All valid rows in one transaction. A second run finds nothing to do."""
        row = await self.imports.get(import_id)
        if row is None or row.status is not ImportStatus.IMPORTING:
            return 0
        try:
            table = await self._table(await self._download(row))
            async with transaction(self.session):
                row = await self.imports.get(import_id, for_update=True)
                if row.status is not ImportStatus.IMPORTING:
                    return 0
                count = await self._write(row, table, user_id)
                row.status, row.finished_at = ImportStatus.DONE, utcnow()
                await self._record("done", row, rows=count)
        except Exception as exc:
            code = exc.code if isinstance(exc, AppException) else "INTERNAL_ERROR"
            logger.error(
                "import_failed",
                import_id=str(import_id),
                code=code,
                error=type(exc).__name__,
            )
            await self._fail(import_id, code)
            await self._tell(user_id, import_id, 0, 0, ImportStatus.FAILED)
            return 0
        await self._tell(user_id, import_id, count, count, ImportStatus.DONE)
        return count

    async def _write(self, row: EmployeeImport, table: list, user_id: UUID) -> int:
        # Nobody else adds employees or changes jobs until it is done.
        await self.settings.lock()
        checked = await self._check(table)
        good = rules.managers_first(r for r in checked if not r.errors)
        known = {item["row"] for item in row.result if self._has_error(item)}
        if {r.row for r in checked if r.errors} != known:
            raise ImportRowsChangedError
        ids: dict[str, UUID] = {}
        reserved = {r.code.casefold() for r in good if r.code}
        for done, item in enumerate(good, start=1):
            manager_id = item.manager_id or (
                item.manager_code and ids[item.manager_code.casefold()]
            )
            job = item.data.job.model_copy(update={"manager_employee_id": manager_id})
            employee = await self.people.add(
                item.data.model_copy(update={"job": job}),
                code=item.code,
                reserved=reserved,
                import_id=row.id,
            )
            if item.code:
                ids[item.code.casefold()] = employee.id
            if done % PROGRESS_EVERY == 0:
                await self._tell(
                    user_id, row.id, done, len(good), ImportStatus.IMPORTING
                )
        return len(good)

    async def _fail(self, import_id: UUID, code: str) -> None:
        async with transaction(self.session):
            row = await self.imports.get(import_id, for_update=True)
            row.status, row.problem = ImportStatus.FAILED, code
            row.finished_at = utcnow()
            await self._record("failed", row, problem=code)

    @staticmethod
    async def _tell(
        user_id: UUID, import_id: UUID, done: int, total: int, status: ImportStatus
    ) -> None:
        await emit_to_user(
            user_id,
            PROGRESS_EVENT,
            {
                "import_id": str(import_id),
                "done": done,
                "total": total,
                "status": status.value,
            },
        )

    # --- Cleaning, at night ----------------------------------------------------------

    async def clean(self) -> int:
        """Delete old files, and close what a dead worker left open."""
        for row in await self.imports.stuck_since(utcnow() - STUCK_AFTER):
            await self._fail(row.id, "INTERNAL_ERROR")
        before = utcnow() - timedelta(days=app_settings.IMPORT_RETENTION_DAYS)
        old = await self.imports.with_file_before(before)
        for row in old:
            await b2.delete_file(row.storage_key)
            async with transaction(self.session):
                row.storage_key = None
                await self._record("delete_file", row, file_name=row.file_name)
        return len(old)

    # --- Helpers -------------------------------------------------------------------

    async def _get(self, import_id: UUID) -> EmployeeImport:
        row = await self.imports.get(import_id)
        if row is None:
            raise NotFoundError
        return row

    @staticmethod
    def _refuse_closed(row: EmployeeImport) -> None:
        if row.status in (ImportStatus.IMPORTING, ImportStatus.DONE):
            raise ImportClosedError

    @staticmethod
    def _is_fresh(row: EmployeeImport) -> bool:
        return row.checked_at is not None and utcnow() - row.checked_at < CHECK_LASTS

    @staticmethod
    async def _download(row: EmployeeImport) -> bytes:
        if row.storage_key is None:
            raise ImportFileGoneError
        content = await b2.download_file(row.storage_key)
        if sha256(content).hexdigest() != row.sha256:
            raise ImportFileChangedError
        return content

    @staticmethod
    async def _table(content: bytes) -> list[tuple[int, list[object]]]:
        try:
            table = await asyncio.to_thread(
                read_table, content, SHEET, app_settings.IMPORT_MAX_ROWS + 1
            )
        except InvalidSheetError:
            raise InvalidImportFileError from None
        if len(table) > app_settings.IMPORT_MAX_ROWS + 1:
            raise ImportTooManyRowsError
        if len(table) == 1:
            raise NothingToImportError
        return table

    async def _columns(self) -> list[Column]:
        labels = {field.key: field.label for field in await self.fields.list_all()}
        return all_columns(await self.hrm_settings.field_rules(), labels)

    async def _headings(self, table: list) -> rules.Headings:
        found = rules.match_headings(table[0][1], await self._columns())
        if found.unknown or found.repeated or found.missing:
            raise ImportColumnsError(found.unknown, found.repeated, found.missing)
        return found

    async def _units(self) -> dict[str, list]:
        """What is in use, by the key of its column."""
        return {
            key: sorted(
                (
                    unit
                    for unit in await self.organization.repository(kind).all()
                    if unit.archived_at is None
                ),
                key=lambda unit: unit.name.casefold(),
            )
            for key, kind in _KINDS.items()
        }

    @staticmethod
    def _title(unit) -> str:
        return unit.name if hasattr(unit, "code") else ""

    @staticmethod
    def _by_name(units: Iterable) -> dict[str, UUID]:
        """A code wins over a name. A name that two of them share finds neither."""
        units = list(units)
        names = [unit.name.casefold() for unit in units]
        found = {
            name: unit.id
            for name, unit in zip(names, units, strict=True)
            if names.count(name) == 1
        }
        return found | {
            unit.code.casefold(): unit.id for unit in units if hasattr(unit, "code")
        }

    async def _check(self, table: list) -> list[rules.CheckedRow]:
        columns = await self._columns()
        headings = (await self._headings(table)).columns
        units = await self._units()
        people = await self.employees.identities()
        settings = await self.settings.read()
        lookups = rules.Lookups(
            refs={key: self._by_name(rows) for key, rows in units.items()},
            branch_entities={b.id: b.legal_entity_id for b in units["branch"]},
            employees={person.employee_code.casefold(): person.id for person in people},
            fields=await self.hrm_settings.field_rules(),
            probation_months=settings.probation_months,
            today=today(),
        )
        tenant_id = current_tenant_id(self.session)

        def check() -> list[rules.CheckedRow]:
            rows = [
                rules.check_row(
                    number,
                    {
                        column.key: cell
                        for column, cell in zip(headings, cells, strict=False)
                        if column
                    },
                    columns,
                    lookups,
                )
                for number, cells in table[1:]
            ]
            rules.check_duplicates(
                rows,
                {person.work_email for person in people if person.work_email},
                {person.nid_index for person in people if person.nid_index},
                lambda nid: blind_index("nid", nid, tenant_id),
            )
            rules.check_managers(rows, lookups.employees)
            return rows

        # Two thousand rows take a second or two.
        return await asyncio.to_thread(check)

    async def _save_check(
        self, row: EmployeeImport, checked: list[rules.CheckedRow]
    ) -> None:
        row.status, row.checked_at = ImportStatus.VALIDATED, utcnow()
        row.problem = None
        row.total_rows = len(checked)
        row.error_rows = sum(bool(r.errors) for r in checked)
        row.valid_rows = row.total_rows - row.error_rows
        row.warning_rows = sum(bool(r.warnings) for r in checked)
        row.result = [
            {
                "row": r.row,
                "employee_code": r.code,
                "messages": [
                    {"level": level, "column": i.column, "message": i.message}
                    for level, issues in (("error", r.errors), ("warning", r.warnings))
                    for i in issues
                ],
            }
            for r in checked
            if r.errors or r.warnings
        ]
        await self.session.flush()

    @staticmethod
    def _has_error(item: dict) -> bool:
        return any(m["level"] == "error" for m in item["messages"])

    async def _record(self, what: str, row: EmployeeImport, **after: object) -> None:
        await self.audit.record(
            f"hrm.import.{what}", "employee_import", row.id, after=after or None
        )

    async def _present(self, rows: list[EmployeeImport]) -> list[ImportPublic]:
        people = await self.users.get_many({row.created_by for row in rows})
        special = {"has_file", "can_start", "created_by"}
        plain = ImportPublic.model_fields.keys() - special
        return [
            ImportPublic(
                **{name: getattr(row, name) for name in plain},
                has_file=row.storage_key is not None,
                can_start=row.status in (ImportStatus.VALIDATED, ImportStatus.FAILED)
                and row.storage_key is not None
                and row.valid_rows > 0
                and self._is_fresh(row),
                created_by=person.name
                if (person := people.get(row.created_by))
                else None,
            )
            for row in rows
        ]
