from datetime import date, datetime
from enum import Enum
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.base_repository import BaseRepository
from app.core.context import get_context
from app.modules.audit.constants import SECRET_WORDS
from app.modules.audit.models.audit_log_model import AuditLog, PlatformAuditLog
from app.modules.audit.repositories.audit_log_repository import (
    AuditLogRepository,
    PlatformAuditLogRepository,
)
from app.modules.audit.schemas.audit_log_schema import AuditLogListQuery

REDACTED = "[redacted]"


def _plain(value):
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, UUID | date | datetime):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _redact(str(k), v) for k, v in value.items()}
    if isinstance(value, list | tuple | set):
        return [_plain(item) for item in value]
    return value


def _redact(name: str, value):
    if value is not None and SECRET_WORDS & set(name.lower().split("_")):
        return REDACTED
    return _plain(value)


def build_diff(before: dict | None, after: dict | None) -> dict:
    """Only the fields that changed, with secret values replaced."""
    before, after = before or {}, after or {}
    return {
        name: {
            "before": _redact(name, before.get(name)),
            "after": _redact(name, after.get(name)),
        }
        for name in sorted({*before, *after})
        if before.get(name) != after.get(name)
    }


class AuditService:
    def __init__(self, session: AsyncSession):
        self.logs = AuditLogRepository(session)
        self.platform_logs = PlatformAuditLogRepository(session)

    async def record(
        self,
        action: str,
        entity_type: str,
        entity_id: UUID | None,
        *,
        before: dict | None = None,
        after: dict | None = None,
    ) -> None:
        """Log an action inside the current tenant, in the caller's transaction."""
        await self.logs.add(
            AuditLog(**self._entry(action, entity_type, entity_id, before, after))
        )

    async def record_platform(
        self,
        action: str,
        entity_type: str,
        entity_id: UUID | None,
        *,
        tenant_id: UUID | None = None,
        before: dict | None = None,
        after: dict | None = None,
    ) -> None:
        """Log an action of platform staff."""
        await self.platform_logs.add(
            PlatformAuditLog(
                **self._entry(action, entity_type, entity_id, before, after),
                tenant_id=tenant_id,
            )
        )

    @staticmethod
    def _entry(action, entity_type, entity_id, before, after) -> dict:
        context = get_context()
        return {
            "actor_id": context.actor_id,
            "action": action,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "changes": build_diff(before, after),
            "ip": context.ip,
            "request_id": context.request_id,
        }

    async def list_logs(self, query: AuditLogListQuery) -> tuple[list[AuditLog], int]:
        return await self._list(self.logs, query)

    async def list_platform_logs(
        self, query: AuditLogListQuery
    ) -> tuple[list[PlatformAuditLog], int]:
        return await self._list(self.platform_logs, query)

    @staticmethod
    async def _list(repository: BaseRepository, query: AuditLogListQuery):
        statement = repository.query()
        for name in ("action", "entity_type", "entity_id"):
            if (value := getattr(query, name)) is not None:
                statement = statement.where(getattr(repository.model, name) == value)
        return await repository.page(
            statement.order_by(repository.model.id.desc()), query
        )
