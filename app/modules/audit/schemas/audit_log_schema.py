from datetime import datetime
from uuid import UUID

from app.core.pagination import ListQuery
from app.core.types import PublicModel


class AuditLogListQuery(ListQuery):
    action: str | None = None
    entity_type: str | None = None
    entity_id: UUID | None = None


class AuditLogPublic(PublicModel):
    id: UUID
    tenant_id: UUID | None
    actor_id: UUID | None
    action: str
    entity_type: str
    entity_id: UUID | None
    changes: dict
    ip: str | None
    request_id: str
    created_at: datetime
