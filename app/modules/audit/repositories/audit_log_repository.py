from uuid import UUID

from sqlalchemy import Select

from app.core.base_repository import BaseRepository
from app.modules.audit.models.audit_log_model import AuditLog, PlatformAuditLog
from app.modules.audit.schemas.audit_log_schema import AuditLogFilter


class _EntryRepository[E: (AuditLog, PlatformAuditLog)](BaseRepository[E]):
    async def actor_ids(self) -> set[UUID]:
        """Everyone who appears in this log."""
        column = self.model.actor_id
        statement = self.query().with_only_columns(column).distinct()
        return set(await self.session.scalars(statement.where(column.is_not(None))))

    def filtered(
        self, filters: AuditLogFilter, only_actors: set[UUID] | None
    ) -> Select[tuple[E]]:
        model, statement = self.model, self.query()
        for name in ("action", "entity_type", "entity_id", "actor_id"):
            if (value := getattr(filters, name)) is not None:
                statement = statement.where(getattr(model, name) == value)
        if only_actors is not None:
            statement = statement.where(model.actor_id.in_(only_actors))
        if filters.created_from:
            statement = statement.where(model.created_at >= filters.created_from)
        if filters.created_to:
            statement = statement.where(model.created_at < filters.created_to)
        # Ids are in the order of creation.
        newest_first = filters.sort == "-created_at"
        return statement.order_by(model.id.desc() if newest_first else model.id)


class AuditLogRepository(_EntryRepository[AuditLog]):
    model = AuditLog


class PlatformAuditLogRepository(_EntryRepository[PlatformAuditLog]):
    model = PlatformAuditLog
