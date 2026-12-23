from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from app.core.pagination import paginated
from app.core.responses import ApiResponse, PaginatedResponse
from app.modules.auth.dependencies.auth_dependency import (
    CurrentUser,
    require_platform_permission,
)
from app.modules.notifications.dependencies.notification_dependency import (
    PlatformNotificationServiceDep,
)
from app.modules.notifications.schemas.notification_schema import (
    NotificationListQuery,
    NotificationPublic,
    UnreadCount,
)
from app.modules.rbac.constants import PLATFORM_TENANT_READ

# Every platform role has this permission. People see only their own notifications.
router = APIRouter(
    prefix="/platform/notifications",
    tags=["Platform"],
    dependencies=[Depends(require_platform_permission(PLATFORM_TENANT_READ))],
)


@router.get("")
async def list_platform_notifications(
    query: Annotated[NotificationListQuery, Query()],
    service: PlatformNotificationServiceDep,
    user: CurrentUser,
) -> PaginatedResponse[NotificationPublic]:
    items, total = await service.list_for(user.user_id, query)
    return paginated(
        [NotificationPublic.model_validate(i) for i in items], total, query
    )


@router.get("/unread-count")
async def count_unread_platform(
    service: PlatformNotificationServiceDep, user: CurrentUser
) -> ApiResponse[UnreadCount]:
    unread = await service.count_unread(user.user_id)
    return ApiResponse(data=UnreadCount(unread=unread))


@router.post("/read-all")
async def mark_all_platform_read(
    service: PlatformNotificationServiceDep, user: CurrentUser
) -> ApiResponse[None]:
    await service.mark_all_read(user.user_id)
    return ApiResponse(message="All notifications marked as read", data=None)


@router.post("/{notification_id}/read")
async def mark_platform_read(
    notification_id: UUID,
    service: PlatformNotificationServiceDep,
    user: CurrentUser,
) -> ApiResponse[NotificationPublic]:
    item = await service.mark_read(notification_id, user.user_id)
    return ApiResponse(data=NotificationPublic.model_validate(item))
