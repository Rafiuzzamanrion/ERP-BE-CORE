import asyncio
from typing import IO
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import transaction
from app.core.excel import build_xlsx
from app.modules.audit.exceptions import ExportTooLargeError
from app.modules.audit.repositories.audit_log_repository import (
    AuditLogRepository,
    PlatformAuditLogRepository,
)
from app.modules.audit.schemas.audit_log_schema import (
    AuditLogFilter,
    AuditLogListQuery,
    AuditLogPublic,
)
from app.modules.audit.services.audit_service import AuditService
from app.modules.tenants.services.tenant_service import TenantService
from app.modules.users.services.user_service import UserService

EXPORT_LIMIT = 20_000

type Repository = AuditLogRepository | PlatformAuditLogRepository


def _describe(changes: dict) -> str:
    return "\n".join(
        f"{name}: {change['before']} -> {change['after']}"
        for name, change in changes.items()
    )


class AuditLogService:
    """Reads the logs. Writing is in AuditService, which every module uses."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.logs = AuditLogRepository(session)
        self.platform_logs = PlatformAuditLogRepository(session)
        self.users = UserService(session)
        self.tenants = TenantService(session)
        self.audit = AuditService(session)

    async def list_logs(
        self, query: AuditLogListQuery
    ) -> tuple[list[AuditLogPublic], int]:
        return await self._list(self.logs, query)

    async def list_platform_logs(
        self, query: AuditLogListQuery
    ) -> tuple[list[AuditLogPublic], int]:
        logs, total = await self._list(self.platform_logs, query)
        return await self._name_tenants(logs), total

    async def export(self, filters: AuditLogFilter, viewer_id: UUID) -> IO[bytes]:
        file = await self._export(self.logs, filters, viewer_id)
        async with transaction(self.session):
            await self.audit.record("audit.log.export", "audit_log", None)
        return file

    async def export_platform(
        self, filters: AuditLogFilter, viewer_id: UUID
    ) -> IO[bytes]:
        file = await self._export(self.platform_logs, filters, viewer_id)
        async with transaction(self.session):
            await self.audit.record_platform("platform.audit.export", "audit_log", None)
        return file

    async def _list(self, repository: Repository, query: AuditLogListQuery):
        statement = repository.filtered(query, await self._people(repository, query))
        entries, total = await repository.page(statement, query)
        return await self._present(entries), total

    async def _export(
        self, repository: Repository, filters: AuditLogFilter, viewer_id: UUID
    ) -> IO[bytes]:
        statement = repository.filtered(
            filters, await self._people(repository, filters)
        )
        entries = await repository.all(statement.limit(EXPORT_LIMIT + 1))
        if len(entries) > EXPORT_LIMIT:
            raise ExportTooLargeError
        # Excel has no time zones, so the heading names the one of the reader.
        name = (await self.users.get(viewer_id)).timezone
        zone = ZoneInfo(name)
        logs = await self._present(entries)
        is_platform = repository is self.platform_logs
        if is_platform:
            await self._name_tenants(logs)
        rows = [
            (
                log.created_at.astimezone(zone).replace(tzinfo=None),
                log.actor_name,
                log.actor_email,
                log.action,
                log.entity_type,
                str(log.entity_id or ""),
                log.entity_email,
                _describe(log.changes),
                log.ip,
                *([log.tenant_name] if is_platform else []),
            )
            for log in logs
        ]
        columns = {
            f"Time ({name})": 22,
            "Name": 24,
            "Email": 30,
            "Action": 28,
            "Type": 14,
            "Record": 38,
            "Account": 30,
            "Changes": 60,
            "IP address": 18,
            **({"Company": 30} if is_platform else {}),
        }
        return await asyncio.to_thread(build_xlsx, "Audit log", columns, rows)

    async def _name_tenants(self, logs: list[AuditLogPublic]) -> list[AuditLogPublic]:
        names = await self.tenants.names_of({log.tenant_id for log in logs})
        for log in logs:
            log.tenant_name = names.get(log.tenant_id)
        return logs

    async def _people(
        self, repository: Repository, filters: AuditLogFilter
    ) -> set[UUID] | None:
        if not filters.search:
            return None
        return await self.users.ids_matching(
            await repository.people_ids(), filters.search
        )

    async def _present(self, entries: list) -> list[AuditLogPublic]:
        people = await self.users.get_many(
            {entry.actor_id for entry in entries}
            | {entry.entity_id for entry in entries if entry.entity_type == "user"}
        )
        result = []
        for entry in entries:
            log = AuditLogPublic.model_validate(entry)
            if person := people.get(entry.actor_id):
                log.actor_name, log.actor_email = person.name, person.email
            if account := people.get(entry.entity_id):
                log.entity_name, log.entity_email = account.name, account.email
            result.append(log)
        return result
