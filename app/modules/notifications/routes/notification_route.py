from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from app.core.pagination import paginated
from app.core.responses import ApiResponse, PaginatedResponse
from app.modules.auth.dependencies.auth_dependency import CurrentTenant
from app.modules.notifications.dependencies.notification_dependency import (
    NotificationServiceDep,
)
from app.modules.notifications.schemas.notification_schema import (
    NotificationListQuery,
    NotificationPublic,
    UnreadCount,
)

# No permission: everyone sees their own notifications, and only those.
router = APIRouter(prefix="/notifications", tags=["Notifications"])


@router.get("")
async def list_notifications(
    query: Annotated[NotificationListQuery, Query()],
    service: NotificationServiceDep,
    tenant: CurrentTenant,
) -> PaginatedResponse[NotificationPublic]:
    items, total = await service.list_for(tenant.user_id, query)
    return paginated(
        [NotificationPublic.model_validate(i) for i in items], total, query
    )


@router.get("/unread-count")
async def count_unread(
    service: NotificationServiceDep, tenant: CurrentTenant
) -> ApiResponse[UnreadCount]:
    unread = await service.count_unread(tenant.user_id)
    return ApiResponse(data=UnreadCount(unread=unread))


@router.post("/read-all")
async def mark_all_read(
    service: NotificationServiceDep, tenant: CurrentTenant
) -> ApiResponse[None]:
    await service.mark_all_read(tenant.user_id)
    return ApiResponse(message="All notifications marked as read", data=None)


@router.post("/{notification_id}/read")
async def mark_read(
    notification_id: UUID, service: NotificationServiceDep, tenant: CurrentTenant
) -> ApiResponse[NotificationPublic]:
    item = await service.mark_read(notification_id, tenant.user_id)
    return ApiResponse(data=NotificationPublic.model_validate(item))
