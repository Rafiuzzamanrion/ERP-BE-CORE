from datetime import date
from hashlib import sha256
from uuid import UUID, uuid7

from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.context import get_context
from app.core.database import transaction
from app.core.exceptions import FieldsError
from app.core.permissions import Scope
from app.core.tenancy import current_tenant_id
from app.core.timezone import today, utcnow
from app.integrations.storage import b2
from app.modules.audit.services.audit_service import AuditService
from app.modules.hrm_core.constants import LinkUse
from app.modules.hrm_core.exceptions import (
    DocumentNotFoundError,
    DocumentReplacedError,
    DocumentTooLargeError,
    EmployeeNotFoundError,
    InvalidDocumentError,
    InvalidReferenceError,
    NumberRequiredError,
)
from app.modules.hrm_core.models.document_model import DocumentType, EmployeeDocument
from app.modules.hrm_core.models.employee_model import Employee
from app.modules.hrm_core.repositories.document_repository import (
    DocumentRepository,
    DocumentTypeRepository,
)
from app.modules.hrm_core.schemas.common_schema import State
from app.modules.hrm_core.schemas.document_schema import (
    DocumentInput,
    DocumentPublic,
    SignedLink,
)
from app.modules.hrm_core.services import document_rules as rules
from app.modules.hrm_core.services.employee_service import EmployeeService
from app.modules.hrm_core.services.personal_number_rules import mask
from app.modules.users.services.user_service import UserService


class DocumentService:
    """Private files of employees. The bucket is never public (ADR-035)."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.documents = DocumentRepository(session)
        self.types = DocumentTypeRepository(session)
        self.employees = EmployeeService(session)
        self.users = UserService(session)
        self.audit = AuditService(session)

    # --- Reading -------------------------------------------------------------------

    async def get_visible(
        self, document_id: UUID, user_id: UUID, scope: Scope
    ) -> EmployeeDocument:
        document = await self.documents.get(document_id)
        if document is None:
            raise DocumentNotFoundError
        try:
            await self.employees.get_visible(document.employee_id, user_id, scope)
        except EmployeeNotFoundError:
            raise DocumentNotFoundError from None
        return document

    async def list_for(self, employee: Employee, state: State) -> list[DocumentPublic]:
        return await self._present(await self.documents.of_employee(employee.id, state))

    async def versions(self, document: EmployeeDocument) -> list[DocumentPublic]:
        return await self._present(await self.documents.versions(document.series_id))

    async def link(self, document: EmployeeDocument, use: LinkUse) -> SignedLink:
        """The only way to a file. Asking for it is what the audit log records."""
        is_download = use is LinkUse.DOWNLOAD
        if not is_download and document.content_type not in rules.PREVIEWED:
            raise InvalidDocumentError("This file can only be downloaded")
        await self._record(use, document, after={"title": document.title})
        url = b2.signed_url(
            document.storage_key,
            document.file_name,
            document.content_type,
            is_download=is_download,
        )
        return SignedLink(url=url, expires_in=b2.SIGNED_URL_SECONDS)

    async def reveal(self, document: EmployeeDocument) -> str | None:
        await self._record("reveal", document, after={"field": "number"})
        return document.number

    # --- Changing ------------------------------------------------------------------

    async def create(
        self, employee: Employee, data: DocumentInput, file: UploadFile
    ) -> DocumentPublic:
        document_id = uuid7()
        return await self._store(employee, data, file, document_id, document_id, None)

    async def replace(
        self,
        employee: Employee,
        old: EmployeeDocument,
        data: DocumentInput,
        file: UploadFile,
    ) -> DocumentPublic:
        """The old file stays as an earlier version."""
        return await self._store(employee, data, file, uuid7(), old.series_id, old)

    async def set_archived(
        self, document: EmployeeDocument, *, is_archived: bool
    ) -> DocumentPublic:
        async with transaction(self.session):
            if document.replaced_at:
                raise DocumentReplacedError
            before = {"archived_at": document.archived_at}
            document.archived_at = utcnow() if is_archived else None
            await self.session.flush()
            await self._record(
                "archive" if is_archived else "restore",
                document,
                before=before,
                after={"archived_at": document.archived_at},
            )
        return (await self._present([document]))[0]

    async def clear_number(self, document: EmployeeDocument) -> DocumentPublic:
        async with transaction(self.session):
            kind = await self.types.get(document.document_type_id)
            if kind.requires_number:
                raise NumberRequiredError
            if document.number is not None:
                document.number = None
                await self.session.flush()
                await self._record(
                    "number.clear", document, after={"title": document.title}
                )
        return (await self._present([document]))[0]

    async def _store(
        self,
        employee: Employee,
        data: DocumentInput,
        file: UploadFile,
        document_id: UUID,
        series_id: UUID,
        old: EmployeeDocument | None,
    ) -> DocumentPublic:
        await self._check_details(data, old)
        content = await file.read(settings.DOCUMENT_MAX_BYTES + 1)
        if len(content) > settings.DOCUMENT_MAX_BYTES:
            raise DocumentTooLargeError
        file_type = rules.type_of(content)
        if file_type is None:
            raise InvalidDocumentError
        # Ids only: the key shows up in logs of the storage provider.
        key = (
            f"tenants/{current_tenant_id(self.session)}/employees/{employee.id}"
            f"/documents/{document_id}.{file_type.extension}"
        )
        document = EmployeeDocument(
            id=document_id,
            employee_id=employee.id,
            series_id=series_id,
            storage_key=key,
            file_name=rules.file_name(file.filename or "", file_type.extension),
            content_type=file_type.content_type,
            size=len(content),
            sha256=sha256(content).hexdigest(),
            uploaded_by=get_context().actor_id,
            **data.model_dump(),
        )
        await b2.upload_file(key, content, file_type.content_type)
        try:
            await self._save(document, old)
        except BaseException:
            # A file that no row points to would stay for ever.
            await b2.delete_file(key)
            raise
        return (await self._present([document]))[0]

    async def _save(
        self, document: EmployeeDocument, old: EmployeeDocument | None
    ) -> None:
        async with transaction(self.session):
            if old:
                old = await self.documents.get(old.id, for_update=True)
                if old.replaced_at:
                    raise DocumentReplacedError
                old.replaced_at = utcnow()
                document.version = old.version + 1
                await self.session.flush()
            await self.documents.add(document)
            await self._record(
                "replace" if old else "create",
                document,
                after={
                    "title": document.title,
                    "file_name": document.file_name,
                    "expires_on": document.expires_on,
                    "version": document.version,
                },
            )

    # --- Helpers -------------------------------------------------------------------

    async def _check_details(
        self, data: DocumentInput, old: EmployeeDocument | None
    ) -> None:
        kind = await self.types.get(data.document_type_id)
        is_kept = old is not None and old.document_type_id == data.document_type_id
        if kind is None or (kind.archived_at and not is_kept):
            raise InvalidReferenceError("document_type_id")
        errors = {}
        if kind.requires_number and not data.number:
            errors["number"] = "Required"
        if kind.requires_expiry and not data.expires_on:
            errors["expires_on"] = "Required"
        if data.issued_on and data.expires_on and data.expires_on < data.issued_on:
            errors["expires_on"] = "Must not be before the issue date"
        if errors:
            raise FieldsError(errors)

    async def _record(
        self, action: str, document: EmployeeDocument, **changes: dict
    ) -> None:
        async with transaction(self.session):
            await self.audit.record(
                f"hrm.document.{action}", "document", document.id, **changes
            )

    async def _present(self, rows: list[EmployeeDocument]) -> list[DocumentPublic]:
        kinds = {kind.id: kind for kind in await self.types.list_all()}
        people = await self.users.get_many({row.uploaded_by for row in rows})
        day = today()
        return [
            self._public(row, kinds[row.document_type_id], people, day) for row in rows
        ]

    @staticmethod
    def _public(
        row: EmployeeDocument, kind: DocumentType, people: dict, day: date
    ) -> DocumentPublic:
        state, days_left = rules.expiry(row.expires_on, day, kind.reminder_days)
        uploader = people.get(row.uploaded_by)
        special = {
            "type": kind,
            "number": mask(row.number),
            "expiry": state,
            "days_left": days_left,
            "can_preview": row.content_type in rules.PREVIEWED,
            "uploaded_by": uploader.name if uploader else None,
        }
        plain = DocumentPublic.model_fields.keys() - special.keys()
        return DocumentPublic(**{name: getattr(row, name) for name in plain}, **special)
