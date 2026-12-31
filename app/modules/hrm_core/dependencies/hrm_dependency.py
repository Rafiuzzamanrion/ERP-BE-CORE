"""Services for the routes, and the records that a caller may reach."""

from collections.abc import Awaitable, Callable
from typing import Annotated
from uuid import UUID

from fastapi import Depends

from app.core.dependencies import DbSession
from app.modules.auth.dependencies.auth_dependency import CurrentTenant
from app.modules.hrm_core.constants import DOCUMENT_READ, EMPLOYEE_READ, LIFECYCLE_READ
from app.modules.hrm_core.models.document_model import EmployeeDocument
from app.modules.hrm_core.models.employee_model import Employee
from app.modules.hrm_core.services.document_service import DocumentService
from app.modules.hrm_core.services.employee_service import EmployeeService
from app.modules.hrm_core.services.import_service import ImportService
from app.modules.hrm_core.services.job_service import JobService
from app.modules.hrm_core.services.lifecycle_service import LifecycleService
from app.modules.hrm_core.services.organization_service import OrganizationService
from app.modules.hrm_core.services.reporting_service import ReportingService
from app.modules.hrm_core.services.settings_service import HrmSettingsService


def _get_organization(session: DbSession) -> OrganizationService:
    return OrganizationService(session)


def _get_reporting(session: DbSession) -> ReportingService:
    return ReportingService(session)


def _get_employees(session: DbSession) -> EmployeeService:
    return EmployeeService(session)


def _get_jobs(session: DbSession) -> JobService:
    return JobService(session)


def _get_settings(session: DbSession) -> HrmSettingsService:
    return HrmSettingsService(session)


def _get_imports(session: DbSession) -> ImportService:
    return ImportService(session)


def _get_lifecycle(session: DbSession) -> LifecycleService:
    return LifecycleService(session)


def _get_documents(session: DbSession) -> DocumentService:
    return DocumentService(session)


OrganizationServiceDep = Annotated[OrganizationService, Depends(_get_organization)]
ReportingServiceDep = Annotated[ReportingService, Depends(_get_reporting)]
EmployeeServiceDep = Annotated[EmployeeService, Depends(_get_employees)]
JobServiceDep = Annotated[JobService, Depends(_get_jobs)]
HrmSettingsServiceDep = Annotated[HrmSettingsService, Depends(_get_settings)]
ImportServiceDep = Annotated[ImportService, Depends(_get_imports)]
LifecycleServiceDep = Annotated[LifecycleService, Depends(_get_lifecycle)]
DocumentServiceDep = Annotated[DocumentService, Depends(_get_documents)]


def _visible(permission: str) -> Callable[..., Awaitable[Employee]]:
    """The employee of the path. The route must also require the permission."""

    async def load(
        employee_id: UUID, service: EmployeeServiceDep, tenant: CurrentTenant
    ) -> Employee:
        return await service.get_visible(
            employee_id, tenant.user_id, tenant.scope(permission)
        )

    return load


async def _editable(
    employee_id: UUID, service: EmployeeServiceDep, tenant: CurrentTenant
) -> Employee:
    return await service.get_editable(employee_id, tenant.user_id, tenant.access)


async def _document(
    document_id: UUID, service: DocumentServiceDep, tenant: CurrentTenant
) -> EmployeeDocument:
    return await service.get_visible(
        document_id, tenant.user_id, tenant.scope(DOCUMENT_READ)
    )


VisibleEmployee = Annotated[Employee, Depends(_visible(EMPLOYEE_READ))]
EmployeeOfDocuments = Annotated[Employee, Depends(_visible(DOCUMENT_READ))]
EmployeeOfLifecycle = Annotated[Employee, Depends(_visible(LIFECYCLE_READ))]
EditableEmployee = Annotated[Employee, Depends(_editable)]
VisibleDocument = Annotated[EmployeeDocument, Depends(_document)]
