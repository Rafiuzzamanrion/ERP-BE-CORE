from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import on_commit, transaction
from app.core.exceptions import NotFoundError
from app.core.socket import emit_to_user
from app.core.timezone import utcnow
from app.modules.notifications.models.notification_model import (
    Notification,
    PlatformNotification,
)
from app.modules.notifications.repositories.notification_repository import (
    NotificationRepository,
    PlatformNotificationRepository,
)
from app.modules.notifications.schemas.notification_schema import (
    NotificationListQuery,
    NotificationPublic,
)


class NotificationService:
    """In-app notifications of the current tenant."""

    repository: type[NotificationRepository | PlatformNotificationRepository] = (
        NotificationRepository
    )

    def __init__(self, session: AsyncSession):
        self.session = session
        self.notifications = self.repository(session)

    async def notify(
        self,
        user_id: UUID,
        *,
        type: str,
        title: str,
        body: str = "",
        data: dict | None = None,
    ) -> Notification | PlatformNotification:
        async with transaction(self.session):
            notification = await self.notifications.add(
                self.notifications.model(
                    user_id=user_id, type=type, title=title, body=body, data=data or {}
                )
            )
            payload = NotificationPublic.model_validate(notification)
            on_commit(
                self.session,
                lambda: emit_to_user(
                    user_id, "notification", payload.model_dump(mode="json")
                ),
            )
        return notification

    async def get(self, notification_id: UUID) -> Notification | PlatformNotification:
        notification = await self.notifications.get(notification_id)
        if notification is None:
            raise NotFoundError
        return notification

    async def list_for(
        self, user_id: UUID, query: NotificationListQuery
    ) -> tuple[list[Notification | PlatformNotification], int]:
        statement = self.notifications.for_user(user_id, unread_only=query.unread_only)
        return await self.notifications.page(
            statement.order_by(self.notifications.model.id.desc()), query
        )

    async def count_unread(self, user_id: UUID) -> int:
        return await self.notifications.count_unread(user_id)

    async def mark_read(
        self, notification_id: UUID, user_id: UUID
    ) -> Notification | PlatformNotification:
        async with transaction(self.session):
            notification = await self.notifications.get(notification_id)
            if notification is None or notification.user_id != user_id:
                raise NotFoundError
            notification.read_at = notification.read_at or utcnow()
        return notification

    async def mark_all_read(self, user_id: UUID) -> None:
        async with transaction(self.session):
            await self.notifications.mark_all_read(user_id)


class PlatformNotificationService(NotificationService):
    """In-app notifications of platform staff."""

    repository = PlatformNotificationRepository
