from collections.abc import Iterable
from datetime import date
from uuid import UUID

from sqlalchemy import func

from app.core.base_repository import BaseRepository
from app.modules.hrm_core.models.document_model import (
    DocumentReminder,
    DocumentType,
    EmployeeDocument,
)
from app.modules.hrm_core.schemas.common_schema import State


class DocumentTypeRepository(BaseRepository[DocumentType]):
    model = DocumentType

    async def list_all(self) -> list[DocumentType]:
        """In the order in which they were made: the shipped ones first."""
        return await self.all(self.query().order_by(DocumentType.id))

    async def find_same(self, name: str) -> DocumentType | None:
        return await self.session.scalar(
            self.query().where(func.lower(DocumentType.name) == name.lower())
        )


class DocumentRepository(BaseRepository[EmployeeDocument]):
    model = EmployeeDocument

    async def of_employee(
        self, employee_id: UUID, state: State
    ) -> list[EmployeeDocument]:
        """The newest version of each document, the newest first."""
        statement = self.query().where(
            EmployeeDocument.employee_id == employee_id,
            EmployeeDocument.replaced_at.is_(None),
        )
        if state != "all":
            is_active = EmployeeDocument.archived_at.is_(None)
            statement = statement.where(is_active if state == "active" else ~is_active)
        return await self.all(statement.order_by(EmployeeDocument.id.desc()))

    async def versions(self, series_id: UUID) -> list[EmployeeDocument]:
        return await self.all(
            self.query()
            .where(EmployeeDocument.series_id == series_id)
            .order_by(EmployeeDocument.version.desc())
        )

    async def has_any(self, employee_id: UUID) -> bool:
        """Archived and replaced ones count as well."""
        statement = self.query().where(EmployeeDocument.employee_id == employee_id)
        return await self.session.scalar(statement.limit(1)) is not None

    async def expiring(self, first: date, last: date) -> list[EmployeeDocument]:
        return await self.all(
            self.query()
            .where(
                EmployeeDocument.expires_on.between(first, last),
                EmployeeDocument.replaced_at.is_(None),
                EmployeeDocument.archived_at.is_(None),
            )
            .order_by(EmployeeDocument.expires_on, EmployeeDocument.id)
            # Two workers must not both send the same reminder.
            .with_for_update(skip_locked=True)
        )


class ReminderRepository(BaseRepository[DocumentReminder]):
    model = DocumentReminder

    async def sent_for(self, document_ids: Iterable[UUID]) -> dict[UUID, set[int]]:
        ids = list(document_ids)
        sent: dict[UUID, set[int]] = {document_id: set() for document_id in ids}
        rows = await self.all(self.query().where(DocumentReminder.document_id.in_(ids)))
        for row in rows:
            sent[row.document_id].add(row.reminder_day)
        return sent
