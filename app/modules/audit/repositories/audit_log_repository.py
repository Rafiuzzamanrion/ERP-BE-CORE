from uuid import UUID

from sqlalchemy import ColumnElement, Select, case, or_

from app.core.base_repository import BaseRepository
from app.modules.audit.models.audit_log_model import AuditLog, PlatformAuditLog
from app.modules.audit.schemas.audit_log_schema import AuditLogFilter


class _EntryRepository[E: (AuditLog, PlatformAuditLog)](BaseRepository[E]):
    def _account(self) -> ColumnElement[UUID]:
        """The account that an entry is about. Other entities are not accounts."""
        return case((self.model.entity_type == "user", self.model.entity_id))

    async def people_ids(self) -> set[UUID]:
        """Everyone who appears in this log, as the actor or as the account."""
        found = set()
        for column in (self.model.actor_id, self._account()):
            statement = self.query().with_only_columns(column).distinct()
            found |= set(await self.session.scalars(statement))
        return found - {None}

    def filtered(
        self, filters: AuditLogFilter, only_people: set[UUID] | None
    ) -> Select[tuple[E]]:
        model, statement = self.model, self.query()
        if (action := filters.action) is not None:
            # "auth." stands for every action that starts with it.
            matches = (
                model.action.startswith(action, autoescape=True)
                if action.endswith(".")
                else model.action == action
            )
            statement = statement.where(matches)
        for name in ("entity_type", "entity_id", "actor_id"):
            if (value := getattr(filters, name)) is not None:
                statement = statement.where(getattr(model, name) == value)
        if only_people is not None:
            statement = statement.where(
                or_(
                    model.actor_id.in_(only_people),
                    self._account().in_(only_people),
                )
            )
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
