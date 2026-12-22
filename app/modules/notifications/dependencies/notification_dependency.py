from typing import Annotated

from fastapi import Depends

from app.core.dependencies import DbSession
from app.modules.notifications.services.notification_service import NotificationService


def get_notification_service(session: DbSession) -> NotificationService:
    return NotificationService(session)


NotificationServiceDep = Annotated[
    NotificationService, Depends(get_notification_service)
]
