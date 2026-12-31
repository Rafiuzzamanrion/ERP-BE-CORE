from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, UploadFile, status
from fastapi.responses import Response

from app.core.csv import csv_response
from app.core.pagination import paginated
from app.core.responses import ApiResponse, PaginatedResponse
from app.integrations.storage.images import store_image
from app.modules.auth.dependencies.auth_dependency import (
    CurrentTenant,
    require_permissions,
)
from app.modules.hrm_core.constants import (
    EMPLOYEE_CREATE,
    EMPLOYEE_READ,
    EMPLOYEE_UPDATE,
    SENSITIVE_READ,
)
from app.modules.hrm_core.dependencies.hrm_dependency import (
    EditableEmployee,
    EmployeeServiceDep,
    JobServiceDep,
    VisibleEmployee,
)
from app.modules.hrm_core.schemas.common_schema import Revealed
from app.modules.hrm_core.schemas.employee_schema import (
    ContactInput,
    ContactPublic,
    EmployeeCreate,
    EmployeeExportQuery,
    EmployeeListItem,
    EmployeeListQuery,
    EmployeePublic,
    EmployeeUpdate,
    JobChange,
    JobHistoryRow,
    NumberInput,
)

router = APIRouter(prefix="/employees")
can_read = Depends(require_permissions(EMPLOYEE_READ))
can_create = Depends(require_permissions(EMPLOYEE_CREATE))
can_update = Depends(require_permissions(EMPLOYEE_UPDATE))


@router.get("", dependencies=[can_read])
async def list_employees(
    query: Annotated[EmployeeListQuery, Query()],
    service: EmployeeServiceDep,
    tenant: CurrentTenant,
) -> PaginatedResponse[EmployeeListItem]:
    rows, total = await service.list_page(query, tenant.user_id, tenant.access)
    return paginated(rows, total, query)


@router.post("", status_code=status.HTTP_201_CREATED, dependencies=[can_create])
async def create_employee(
    data: EmployeeCreate, service: EmployeeServiceDep
) -> ApiResponse[EmployeePublic]:
    return ApiResponse(message="Employee added", data=await service.create(data))


@router.get("/export", dependencies=[can_read])
async def export_employees(
    query: Annotated[EmployeeExportQuery, Query()],
    service: EmployeeServiceDep,
    tenant: CurrentTenant,
) -> Response:
    content = await service.export(query, tenant.user_id, tenant.access)
    return csv_response(content, "employees")


@router.get("/{employee_id}", dependencies=[can_read])
async def get_employee(
    employee: VisibleEmployee, service: EmployeeServiceDep
) -> ApiResponse[EmployeePublic]:
    return ApiResponse(data=await service.detail(employee))


@router.patch("/{employee_id}", dependencies=[can_update])
async def update_employee(
    data: EmployeeUpdate,
    employee: EditableEmployee,
    service: EmployeeServiceDep,
    tenant: CurrentTenant,
) -> ApiResponse[EmployeePublic]:
    updated = await service.update(employee, data, tenant.access)
    return ApiResponse(message="Employee updated", data=updated)


@router.delete("/{employee_id}", dependencies=[can_create])
async def delete_employee(
    employee_id: UUID, service: EmployeeServiceDep
) -> ApiResponse[None]:
    """Only for a mistake: within 24 hours, and without documents."""
    await service.delete(employee_id)
    return ApiResponse(message="Employee deleted", data=None)


@router.put("/{employee_id}/photo", dependencies=[can_update])
async def set_employee_photo(
    file: UploadFile, employee: EditableEmployee, service: EmployeeServiceDep
) -> ApiResponse[EmployeePublic]:
    image = await store_image(file, "employees")
    updated = await service.set_photo(employee, image)
    return ApiResponse(message="Photo saved", data=updated)


@router.delete("/{employee_id}/photo", dependencies=[can_update])
async def remove_employee_photo(
    employee: EditableEmployee, service: EmployeeServiceDep
) -> ApiResponse[EmployeePublic]:
    updated = await service.set_photo(employee, None)
    return ApiResponse(message="Photo removed", data=updated)


@router.post(
    "/{employee_id}/reveal",
    dependencies=[Depends(require_permissions(EMPLOYEE_READ, SENSITIVE_READ))],
)
async def reveal_number(
    data: NumberInput, employee: VisibleEmployee, service: EmployeeServiceDep
) -> ApiResponse[Revealed]:
    """One full number. Each time is an entry in the audit log."""
    value = await service.reveal(employee, data.field)
    return ApiResponse(data=Revealed(value=value))


@router.post(
    "/{employee_id}/clear-number",
    dependencies=[Depends(require_permissions(EMPLOYEE_UPDATE, SENSITIVE_READ))],
)
async def clear_number(
    data: NumberInput, employee: EditableEmployee, service: EmployeeServiceDep
) -> ApiResponse[EmployeePublic]:
    updated = await service.clear_number(employee, data.field)
    return ApiResponse(message="Number cleared", data=updated)


@router.get("/{employee_id}/job-history", dependencies=[can_read])
async def get_job_history(
    employee: VisibleEmployee, service: JobServiceDep
) -> ApiResponse[list[JobHistoryRow]]:
    return ApiResponse(data=await service.history(employee.id))


@router.post(
    "/{employee_id}/job-history",
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_update],
)
async def change_job(
    data: JobChange, employee: EditableEmployee, service: JobServiceDep
) -> ApiResponse[JobHistoryRow]:
    row = await service.change(employee.id, data)
    return ApiResponse(message="Job history updated", data=row)


@router.delete("/{employee_id}/job-history/{job_id}", dependencies=[can_update])
async def cancel_planned_change(
    job_id: UUID, employee: EditableEmployee, service: JobServiceDep
) -> ApiResponse[None]:
    await service.cancel(employee.id, job_id)
    return ApiResponse(message="Planned change cancelled", data=None)


@router.get("/{employee_id}/contacts", dependencies=[can_read])
async def list_contacts(
    employee: VisibleEmployee, service: EmployeeServiceDep
) -> ApiResponse[list[ContactPublic]]:
    rows = await service.list_contacts(employee)
    return ApiResponse(data=[ContactPublic.model_validate(row) for row in rows])


@router.post(
    "/{employee_id}/contacts",
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_update],
)
async def add_contact(
    data: ContactInput, employee: EditableEmployee, service: EmployeeServiceDep
) -> ApiResponse[ContactPublic]:
    row = await service.add_contact(employee, data)
    return ApiResponse(message="Contact added", data=ContactPublic.model_validate(row))


@router.put("/{employee_id}/contacts/{contact_id}", dependencies=[can_update])
async def update_contact(
    contact_id: UUID,
    data: ContactInput,
    employee: EditableEmployee,
    service: EmployeeServiceDep,
) -> ApiResponse[ContactPublic]:
    row = await service.update_contact(employee, contact_id, data)
    return ApiResponse(message="Contact saved", data=ContactPublic.model_validate(row))


@router.delete("/{employee_id}/contacts/{contact_id}", dependencies=[can_update])
async def delete_contact(
    contact_id: UUID, employee: EditableEmployee, service: EmployeeServiceDep
) -> ApiResponse[None]:
    await service.delete_contact(employee, contact_id)
    return ApiResponse(message="Contact deleted", data=None)
