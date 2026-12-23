from typing import Annotated

from fastapi import Depends

from app.core.dependencies import DbSession
from app.modules.notifications.services.notification_service import (
    NotificationService,
    PlatformNotificationService,
)


def get_notification_service(session: DbSession) -> NotificationService:
    return NotificationService(session)


NotificationServiceDep = Annotated[
    NotificationService, Depends(get_notification_service)
]


def get_platform_notification_service(
    session: DbSession,
) -> PlatformNotificationService:
    return PlatformNotificationService(session)


PlatformNotificationServiceDep = Annotated[
    PlatformNotificationService, Depends(get_platform_notification_service)
]
