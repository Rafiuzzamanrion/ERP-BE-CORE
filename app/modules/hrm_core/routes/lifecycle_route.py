from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.core.pagination import paginated
from app.core.responses import ApiResponse, PaginatedResponse
from app.modules.auth.dependencies.auth_dependency import (
    CurrentTenant,
    require_permissions,
)
from app.modules.hrm_core.constants import LIFECYCLE_READ, LIFECYCLE_REQUEST
from app.modules.hrm_core.dependencies.hrm_dependency import (
    EmployeeOfLifecycle,
    LifecycleServiceDep,
)
from app.modules.hrm_core.schemas.lifecycle_schema import (
    DuePublic,
    DueQuery,
    LifecycleCreate,
    LifecyclePublic,
    LifecycleQuery,
)

router = APIRouter()
can_read = Depends(require_permissions(LIFECYCLE_READ))
can_request = Depends(require_permissions(LIFECYCLE_REQUEST))


@router.get("/lifecycle", dependencies=[can_read])
async def list_actions(
    query: Annotated[LifecycleQuery, Query()],
    service: LifecycleServiceDep,
    tenant: CurrentTenant,
) -> PaginatedResponse[LifecyclePublic]:
    rows, total = await service.list_page(query, tenant.user_id, tenant.access)
    return paginated(rows, total, query)


@router.get("/lifecycle/due", dependencies=[can_read])
async def list_due_soon(
    query: Annotated[DueQuery, Query()],
    service: LifecycleServiceDep,
    tenant: CurrentTenant,
) -> PaginatedResponse[DuePublic]:
    """Probations and contracts that end in the next 60 days, or have ended."""
    rows, total = await service.list_due(query, tenant.user_id, tenant.access)
    return paginated(rows, total, query)


@router.post("/lifecycle/{action_id}/cancel", dependencies=[can_read])
async def cancel_action(
    action_id: UUID, service: LifecycleServiceDep, tenant: CurrentTenant
) -> ApiResponse[None]:
    """By whoever asked for it, or with `hrm.lifecycle.manage`."""
    await service.cancel(action_id, tenant.user_id, tenant.access)
    return ApiResponse(message="Change cancelled", data=None)


@router.get("/employees/{employee_id}/lifecycle", dependencies=[can_read])
async def list_actions_of_employee(
    employee: EmployeeOfLifecycle,
    service: LifecycleServiceDep,
    tenant: CurrentTenant,
) -> ApiResponse[list[LifecyclePublic]]:
    return ApiResponse(
        data=await service.of_employee(employee, tenant.user_id, tenant.access)
    )


@router.post(
    "/employees/{employee_id}/lifecycle",
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_request],
)
async def request_action(
    employee_id: UUID,
    data: LifecycleCreate,
    service: LifecycleServiceDep,
    tenant: CurrentTenant,
) -> ApiResponse[LifecyclePublic]:
    action = await service.create(employee_id, data, tenant.user_id, tenant.access)
    return ApiResponse(message="Sent for approval", data=action)
