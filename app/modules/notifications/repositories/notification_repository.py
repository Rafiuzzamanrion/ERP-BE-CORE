from uuid import UUID

from sqlalchemy import Select, func, select, update
from sqlalchemy.dialects.postgresql import insert

from app.core.base_repository import BaseRepository
from app.core.timezone import utcnow
from app.modules.notifications.models.notification_model import (
    EmailTemplate,
    Notification,
    PlatformNotification,
)


class _InboxRepository[N: (Notification, PlatformNotification)](BaseRepository[N]):
    def for_user(self, user_id: UUID, *, unread_only: bool) -> Select:
        statement = self.query().where(self.model.user_id == user_id)
        if unread_only:
            statement = statement.where(self.model.read_at.is_(None))
        return statement

    async def count_unread(self, user_id: UUID) -> int:
        statement = self.for_user(user_id, unread_only=True)
        return (
            await self.session.scalar(
                select(func.count()).select_from(statement.subquery())
            )
            or 0
        )

    async def mark_all_read(self, user_id: UUID) -> None:
        unread = self.for_user(user_id, unread_only=True)
        await self.session.execute(
            update(self.model)
            .where(self.model.id.in_(unread.with_only_columns(self.model.id)))
            .values(read_at=utcnow())
        )


class NotificationRepository(_InboxRepository[Notification]):
    model = Notification


class PlatformNotificationRepository(_InboxRepository[PlatformNotification]):
    model = PlatformNotification


class EmailTemplateRepository(BaseRepository[EmailTemplate]):
    model = EmailTemplate

    async def get_by_key(self, key: str) -> EmailTemplate | None:
        return await self.session.scalar(self.query().where(EmailTemplate.key == key))

    async def add_if_missing(self, key: str, **values: str) -> None:
        await self.session.execute(
            insert(EmailTemplate)
            .values(key=key, **values)
            .on_conflict_do_nothing(index_elements=["key"])
        )
