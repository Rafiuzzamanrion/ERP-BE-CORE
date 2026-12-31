from collections.abc import Container
from datetime import date
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings as app_settings
from app.core.database import transaction
from app.core.exceptions import FieldsError, NotFoundError
from app.core.timezone import today, utcnow
from app.modules.audit.services.audit_service import AuditService
from app.modules.hrm_core.constants import CustomFieldType
from app.modules.hrm_core.exceptions import AlreadyExistsError
from app.modules.hrm_core.models.document_model import DocumentType
from app.modules.hrm_core.models.employee_model import CustomField
from app.modules.hrm_core.repositories.document_repository import (
    DocumentTypeRepository,
)
from app.modules.hrm_core.repositories.employee_repository import (
    CustomFieldRepository,
    EmployeeRepository,
)
from app.modules.hrm_core.repositories.organization_repository import (
    SettingsRepository,
)
from app.modules.hrm_core.schemas.settings_schema import (
    CustomFieldCreate,
    CustomFieldUpdate,
    DocumentTypeInput,
    HrmSettingsInput,
    HrmSettingsPublic,
)
from app.modules.hrm_core.services import custom_field_rules
from app.modules.hrm_core.services.custom_field_rules import FieldRule
from app.modules.hrm_core.services.employee_code_rules import render


class HrmSettingsService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.settings = SettingsRepository(session)
        self.fields = CustomFieldRepository(session)
        self.types = DocumentTypeRepository(session)
        self.employees = EmployeeRepository(session)
        self.audit = AuditService(session)

    # --- Employee codes ------------------------------------------------------------

    async def read(self) -> HrmSettingsPublic:
        async with transaction(self.session):
            settings = await self.settings.read()
        code, _ = await self._free_code(settings, today())
        return HrmSettingsPublic(
            **{name: getattr(settings, name) for name in HrmSettingsInput.model_fields},
            next_employee_code=code,
            document_max_bytes=app_settings.DOCUMENT_MAX_BYTES,
        )

    async def update(self, data: HrmSettingsInput) -> HrmSettingsPublic:
        async with transaction(self.session):
            settings = await self.settings.lock()
            await self._change(settings, data.model_dump(), "settings", None)
        return await self.read()

    async def take_code(
        self, joined: date, reserved: Container[str] = frozenset()
    ) -> str:
        """The next free code. Call it inside a transaction: it locks the settings.

        `reserved` has codes in lower case that others are about to get.
        """
        settings = await self.settings.lock()
        code, number = await self._free_code(settings, joined, reserved)
        settings.next_employee_number = number + 1
        return code

    async def _free_code(
        self, settings, joined: date, reserved: Container[str] = frozenset()
    ) -> tuple[str, int]:
        number = settings.next_employee_number
        while (
            code := render(settings.employee_code_pattern, number, joined)
        ).casefold() in reserved or await self.employees.has_code(code):
            number += 1
        return code, number

    # --- Custom fields -------------------------------------------------------------

    async def list_fields(self) -> list[CustomField]:
        return await self.fields.list_all()

    async def field_rules(self) -> list[FieldRule]:
        return [
            FieldRule(
                key=field.key,
                type=field.type,
                options=tuple(field.options),
                required=field.required,
                archived=field.archived_at is not None,
            )
            for field in await self.fields.list_all()
        ]

    async def create_field(self, data: CustomFieldCreate) -> CustomField:
        async with transaction(self.session):
            await self.settings.lock()
            values = self._field_values(data.type, data)
            taken = {field.key for field in await self.fields.list_all()}
            key = custom_field_rules.make_key(data.label, taken)
            field = await self.fields.add(
                CustomField(key=key, type=data.type, **values)
            )
            await self.audit.record(
                "hrm.custom_field.create",
                "custom_field",
                field.id,
                after={"key": key, "type": data.type, **values},
            )
        return field

    async def update_field(
        self, field_id: UUID, data: CustomFieldUpdate
    ) -> CustomField:
        async with transaction(self.session):
            field = await self._get(self.fields, field_id)
            values = self._field_values(field.type, data)
            await self._change(field, values, "custom_field", field.id)
        return field

    async def archive_field(self, field_id: UUID, *, restore: bool) -> CustomField:
        return await self._archive(self.fields, field_id, "custom_field", restore)

    @staticmethod
    def _field_values(kind: CustomFieldType, data: CustomFieldUpdate) -> dict:
        is_select = kind is CustomFieldType.SELECT
        if is_select and not data.options:
            raise FieldsError({"options": "Add at least one option"})
        values = data.model_dump(exclude={"type"})
        return values if is_select else values | {"options": []}

    # --- Document types ------------------------------------------------------------

    async def list_types(self) -> list[DocumentType]:
        return await self.types.list_all()

    async def create_type(self, data: DocumentTypeInput) -> DocumentType:
        async with transaction(self.session):
            await self._check_name(data.name, None)
            row = await self.types.add(DocumentType(**data.model_dump()))
            await self.audit.record(
                "hrm.document_type.create",
                "document_type",
                row.id,
                after=data.model_dump(),
            )
        return row

    async def update_type(self, type_id: UUID, data: DocumentTypeInput) -> DocumentType:
        async with transaction(self.session):
            row = await self._get(self.types, type_id)
            await self._check_name(data.name, row)
            await self._change(row, data.model_dump(), "document_type", row.id)
        return row

    async def archive_type(self, type_id: UUID, *, restore: bool) -> DocumentType:
        return await self._archive(self.types, type_id, "document_type", restore)

    async def _check_name(self, name: str, row: DocumentType | None) -> None:
        same = await self.types.find_same(name)
        if same and same is not row:
            raise AlreadyExistsError("name")

    # --- Helpers -------------------------------------------------------------------

    @staticmethod
    async def _get(repository, row_id: UUID):
        row = await repository.get(row_id, for_update=True)
        if row is None:
            raise NotFoundError
        return row

    async def _change(self, row, values: dict, kind: str, row_id: UUID | None) -> None:
        before = {name: getattr(row, name) for name in values}
        for name, value in values.items():
            setattr(row, name, value)
        await self.session.flush()
        if before != values:
            await self.audit.record(
                f"hrm.{kind}.update", kind, row_id, before=before, after=values
            )

    async def _archive(self, repository, row_id: UUID, kind: str, restore: bool):
        """Records that use it keep it. It cannot be chosen any more."""
        async with transaction(self.session):
            row = await self._get(repository, row_id)
            before = {"archived_at": row.archived_at}
            row.archived_at = None if restore else utcnow()
            await self.session.flush()
            await self.audit.record(
                f"hrm.{kind}.{'restore' if restore else 'archive'}",
                kind,
                row_id,
                before=before,
                after={"archived_at": row.archived_at},
            )
        return row
