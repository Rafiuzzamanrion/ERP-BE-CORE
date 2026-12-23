from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.core.pagination import paginated
from app.core.responses import ApiResponse, PaginatedResponse
from app.modules.auth.dependencies.auth_dependency import (
    CurrentUser,
    require_platform_permission,
)
from app.modules.rbac.constants import PLATFORM_STAFF_MANAGE
from app.modules.rbac.dependencies.rbac_dependency import StaffServiceDep
from app.modules.rbac.schemas.staff_schema import (
    StaffAssign,
    StaffListQuery,
    StaffPublic,
)

router = APIRouter(
    prefix="/platform/staff",
    tags=["Platform"],
    dependencies=[Depends(require_platform_permission(PLATFORM_STAFF_MANAGE))],
)


@router.get("")
async def list_staff(
    query: Annotated[StaffListQuery, Query()], service: StaffServiceDep
) -> PaginatedResponse[StaffPublic]:
    staff, total = await service.list_staff(query)
    return paginated(staff, total, query)


@router.put("")
async def assign_staff(
    data: StaffAssign, service: StaffServiceDep, user: CurrentUser
) -> ApiResponse[StaffPublic]:
    return ApiResponse(
        message="Role assigned", data=await service.assign(data, user.user_id)
    )


@router.delete("/{user_id}")
async def remove_staff(
    user_id: UUID, service: StaffServiceDep, user: CurrentUser
) -> ApiResponse[None]:
    await service.remove(user_id, user.user_id)
    return ApiResponse(message="Role removed", data=None)
