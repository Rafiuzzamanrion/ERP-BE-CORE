from collections.abc import Callable
from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import transaction
from app.core.exceptions import NotFoundError
from app.core.timezone import today, utcnow
from app.core.types import InputModel
from app.integrations.storage.cloudinary import StoredImage
from app.integrations.storage.images import swap_image
from app.modules.audit.services.audit_service import AuditService
from app.modules.hrm_core.constants import (
    DEFAULT_REMINDER_DAYS,
    DOCUMENT_TYPES,
    HEAD_OFFICE,
    OrgKind,
)
from app.modules.hrm_core.exceptions import (
    AlreadyExistsError,
    DefaultLegalEntityError,
    DepartmentLoopError,
    InUseError,
    InvalidReferenceError,
)
from app.modules.hrm_core.models.document_model import DocumentType
from app.modules.hrm_core.models.organization_model import (
    Branch,
    CostCentre,
    Department,
    Designation,
    Grade,
    LegalEntity,
    OrgUnit,
)
from app.modules.hrm_core.repositories.document_repository import (
    DocumentTypeRepository,
)
from app.modules.hrm_core.repositories.employee_repository import (
    EmployeeRepository,
    JobRepository,
)
from app.modules.hrm_core.repositories.organization_repository import (
    DepartmentRepository,
    LegalEntityRepository,
    OrgRepository,
    SettingsRepository,
)
from app.modules.hrm_core.schemas.common_schema import Address
from app.modules.hrm_core.schemas.organization_schema import (
    BranchPublic,
    CostCentrePublic,
    DepartmentNode,
    DepartmentPublic,
    DesignationPublic,
    GradePublic,
    LegalEntityPublic,
    OrgQuery,
)
from app.modules.hrm_core.services import archive_rules
from app.modules.hrm_core.services.personal_number_rules import mask
from app.modules.hrm_core.services.reporting_rules import leads_to


@dataclass(frozen=True)
class Kind:
    model: type[OrgUnit]
    public: type
    # The column of a job row that holds it.
    job_column: str
    # What must be different for every record.
    unique: str = "code"
    # Its own references: the column, how the answer calls it, and what it points to.
    refs: dict[str, tuple[str, OrgKind]] = field(default_factory=dict)
    # Other records that need it: how the error calls them, the model, the column.
    needed_by: tuple[tuple[str, type[OrgUnit], str], ...] = ()


KINDS: dict[OrgKind, Kind] = {
    OrgKind.LEGAL_ENTITY: Kind(
        LegalEntity,
        LegalEntityPublic,
        "legal_entity_id",
        unique="name",
        needed_by=(("branches", Branch, "legal_entity_id"),),
    ),
    OrgKind.BRANCH: Kind(
        Branch,
        BranchPublic,
        "branch_id",
        refs={"legal_entity_id": ("legal_entity", OrgKind.LEGAL_ENTITY)},
    ),
    OrgKind.DEPARTMENT: Kind(
        Department,
        DepartmentPublic,
        "department_id",
        refs={
            "parent_id": ("parent", OrgKind.DEPARTMENT),
            "cost_centre_id": ("cost_centre", OrgKind.COST_CENTRE),
        },
        needed_by=(("departments", Department, "parent_id"),),
    ),
    OrgKind.DESIGNATION: Kind(
        Designation,
        DesignationPublic,
        "designation_id",
        unique="name",
        refs={"grade_id": ("grade", OrgKind.GRADE)},
    ),
    OrgKind.GRADE: Kind(
        Grade,
        GradePublic,
        "grade_id",
        needed_by=(("designations", Designation, "grade_id"),),
    ),
    OrgKind.COST_CENTRE: Kind(
        CostCentre,
        CostCentrePublic,
        "cost_centre_id",
        needed_by=(("departments", Department, "cost_centre_id"),),
    ),
}
# These come back masked, so an empty one means "as it was".
_MASKED = ("tin", "bin")


class OrganizationService:
    """The six kinds of records that a job is made of. All of them work the same."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.settings = SettingsRepository(session)
        self.legal_entities = LegalEntityRepository(session)
        self.departments = DepartmentRepository(session)
        self.document_types = DocumentTypeRepository(session)
        self.employees = EmployeeRepository(session)
        self.jobs = JobRepository(session)
        self.audit = AuditService(session)

    def repository(self, kind: OrgKind) -> OrgRepository:
        return OrgRepository(self.session, KINDS[kind].model)

    # --- Reading -------------------------------------------------------------------

    async def list_page(self, kind: OrgKind, query: OrgQuery) -> tuple[list, int]:
        rows, total = await self.repository(kind).list_page(query)
        return await self._present(kind, rows), total

    async def department_tree(self) -> list[DepartmentNode]:
        rows = await self.departments.active()
        heads = await self.employees.many(row.head_employee_id for row in rows)
        counts = await self.jobs.headcount("department_id", today())
        ids = {row.id for row in rows}
        return [
            DepartmentNode(
                id=row.id,
                name=row.name,
                code=row.code,
                parent_id=row.parent_id if row.parent_id in ids else None,
                head=heads.get(row.head_employee_id),
                employee_count=counts.get(row.id, 0),
            )
            for row in rows
        ]

    # --- Changing ------------------------------------------------------------------

    async def ensure_defaults(self, company_name: str) -> None:
        """What every company starts with. Harmless if it is there already."""
        async with transaction(self.session):
            await self.settings.lock()
            entity = await self.legal_entities.default()
            if entity is None:
                entity = await self.legal_entities.add(
                    LegalEntity(name=company_name, is_default=True)
                )
                name, code = HEAD_OFFICE
                await self.repository(OrgKind.BRANCH).add(
                    Branch(legal_entity_id=entity.id, name=name, code=code)
                )
            if not await self.document_types.list_all():
                for name, needs_number, needs_expiry in DOCUMENT_TYPES:
                    await self.document_types.add(
                        DocumentType(
                            name=name,
                            requires_number=needs_number,
                            requires_expiry=needs_expiry,
                            reminder_days=list(DEFAULT_REMINDER_DAYS),
                        )
                    )

    async def create(self, kind: OrgKind, data: InputModel):
        async with transaction(self.session):
            await self.settings.lock()
            values = self._values(data)
            await self._check(kind, None, values)
            if kind is OrgKind.LEGAL_ENTITY:
                await self._move_default(None, values)
            row = await self.repository(kind).add(KINDS[kind].model(**values))
            await self.audit.record(f"hrm.{kind}.create", kind, row.id, after=values)
        return await self._one(kind, row)

    async def update(self, kind: OrgKind, row_id: UUID, data: InputModel):
        async with transaction(self.session):
            await self.settings.lock()
            row = await self._get(kind, row_id)
            values = self._values(data)
            before = {name: getattr(row, name) for name in values}
            await self._check(kind, row, values)
            if kind is OrgKind.LEGAL_ENTITY:
                await self._move_default(row, values)
            for name, value in values.items():
                setattr(row, name, value)
            await self.session.flush()
            await self._record(kind, "update", row, before, values)
        return await self._one(kind, row)

    async def archive(self, kind: OrgKind, row_id: UUID):
        async with transaction(self.session):
            await self.settings.lock()
            row = await self._get(kind, row_id)
            if kind is OrgKind.LEGAL_ENTITY and row.is_default:
                raise DefaultLegalEntityError
            if usage := archive_rules.in_use(await self._usage(kind, row_id)):
                raise InUseError(usage)
            await self._set_archived(kind, row, "archive")
        return await self._one(kind, row)

    async def restore(self, kind: OrgKind, row_id: UUID):
        async with transaction(self.session):
            await self.settings.lock()
            row = await self._get(kind, row_id)
            await self._check_refs(
                kind, {name: getattr(row, name) for name in KINDS[kind].refs}
            )
            await self._set_archived(kind, row, "restore")
        return await self._one(kind, row)

    async def set_logo(
        self, entity_id: UUID, image: StoredImage | None
    ) -> LegalEntityPublic:
        kind = OrgKind.LEGAL_ENTITY
        async with transaction(self.session):
            row = await self._get(kind, entity_id)
            before = {"logo_url": row.logo_url}
            swap_image(self.session, row, "logo", image)
            await self._record(kind, "update", row, before, {"logo_url": row.logo_url})
        return await self._one(kind, row)

    async def clear_number(self, entity_id: UUID, field: str) -> LegalEntityPublic:
        kind = OrgKind.LEGAL_ENTITY
        async with transaction(self.session):
            await self.settings.lock()
            row = await self._get(kind, entity_id)
            if getattr(row, field) is not None:
                setattr(row, field, None)
                await self.session.flush()
                await self.audit.record(
                    f"hrm.{kind}.number.clear", kind, row.id, after={"field": field}
                )
        return await self._one(kind, row)

    # --- Helpers -------------------------------------------------------------------

    async def _get(self, kind: OrgKind, row_id: UUID) -> OrgUnit:
        row = await self.repository(kind).get(row_id)
        if row is None:
            raise NotFoundError
        return row

    @staticmethod
    def _values(data: InputModel) -> dict:
        values = data.model_dump()
        for name in _MASKED:
            if values.get(name, "") is None:
                del values[name]
        if "address" in values:
            values["address"] = Address.stored(values["address"])
        if values.get("is_default", False) is None:
            del values["is_default"]
        return values

    async def _check(self, kind: OrgKind, row: OrgUnit | None, values: dict) -> None:
        unique = KINDS[kind].unique
        same = await self.repository(kind).find_same(unique, values[unique])
        if same and same is not row:
            raise AlreadyExistsError(unique)
        # A reference that stays may have been archived since.
        await self._check_refs(
            kind,
            {
                name: values[name]
                for name in KINDS[kind].refs
                if row is None or getattr(row, name) != values[name]
            },
        )
        if kind is OrgKind.DEPARTMENT:
            head = values["head_employee_id"]
            if head and await self.employees.get(head) is None:
                raise InvalidReferenceError("head_employee_id")
            if row and leads_to(
                values["parent_id"], row.id, await self.departments.parents()
            ):
                raise DepartmentLoopError

    async def _check_refs(self, kind: OrgKind, refs: dict[str, UUID | None]) -> None:
        for name, value in refs.items():
            if value is None:
                continue
            target = await self.repository(KINDS[kind].refs[name][1]).get(value)
            if target is None or target.archived_at:
                raise InvalidReferenceError(name)

    async def _move_default(self, row: LegalEntity | None, values: dict) -> None:
        """There is always exactly one default."""
        wanted = values.get("is_default")
        if row and row.is_default:
            if wanted is False:
                raise DefaultLegalEntityError
        elif wanted:
            if row and row.archived_at:
                raise DefaultLegalEntityError
            (await self.legal_entities.default()).is_default = False
            await self.session.flush()

    async def _usage(self, kind: OrgKind, row_id: UUID) -> dict[str, int]:
        counts = await self.jobs.headcount(KINDS[kind].job_column, today())
        usage = {"employees": counts.get(row_id, 0)}
        for name, model, column in KINDS[kind].needed_by:
            repository = OrgRepository(self.session, model)
            usage[name] = await repository.count_active(column, row_id)
        return usage

    async def _set_archived(self, kind: OrgKind, row: OrgUnit, action: str) -> None:
        before = {"archived_at": row.archived_at}
        row.archived_at = utcnow() if action == "archive" else None
        await self.session.flush()
        await self._record(kind, action, row, before, {"archived_at": row.archived_at})

    async def _record(
        self, kind: OrgKind, action: str, row: OrgUnit, before: dict, after: dict
    ) -> None:
        if before != after:
            await self.audit.record(
                f"hrm.{kind}.{action}", kind, row.id, before=before, after=after
            )

    async def _one(self, kind: OrgKind, row: OrgUnit):
        return (await self._present(kind, [row]))[0]

    async def _present(self, kind: OrgKind, rows: list[OrgUnit]) -> list:
        spec = KINDS[kind]
        counts = await self.jobs.headcount(spec.job_column, today())
        names: dict[str, Callable[[OrgUnit], object]] = {}
        for column, (name, target) in spec.refs.items():
            found = await self.repository(target).many(getattr(r, column) for r in rows)
            names[name] = lambda row, c=column, f=found: f.get(getattr(row, c))
        if kind is OrgKind.DEPARTMENT:
            heads = await self.employees.many(r.head_employee_id for r in rows)
            names["head"] = lambda row: heads.get(row.head_employee_id)
        if kind is OrgKind.LEGAL_ENTITY:
            names |= {
                name: lambda row, n=name: mask(getattr(row, n)) for name in _MASKED
            }
        fields = spec.public.model_fields.keys() - names.keys() - {"employee_count"}
        return [
            spec.public(
                **{name: getattr(row, name) for name in fields},
                **{name: read(row) for name, read in names.items()},
                employee_count=counts.get(row.id, 0),
            )
            for row in rows
        ]
