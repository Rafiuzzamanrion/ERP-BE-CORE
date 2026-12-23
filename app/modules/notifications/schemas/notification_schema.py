from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from app.core.pagination import ListQuery
from app.core.types import PublicModel


class NotificationListQuery(ListQuery):
    unread_only: bool = False


class NotificationPublic(PublicModel):
    id: UUID
    tenant_id: UUID | None = Field(None, description="None for platform staff")
    type: str
    title: str
    body: str
    data: dict
    read_at: datetime | None
    created_at: datetime


class UnreadCount(BaseModel):
    unread: int
