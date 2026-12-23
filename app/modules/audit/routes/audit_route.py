from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse

from app.core.excel import xlsx_response
from app.core.pagination import paginated
from app.core.responses import PaginatedResponse
from app.modules.audit.constants import AUDIT_EXPORT, AUDIT_READ
from app.modules.audit.dependencies.audit_dependency import AuditLogServiceDep
from app.modules.audit.schemas.audit_log_schema import (
    AuditLogFilter,
    AuditLogListQuery,
    AuditLogPublic,
)
from app.modules.auth.dependencies.auth_dependency import (
    CurrentUser,
    require_permissions,
    require_platform_permission,
)
from app.modules.rbac.constants import PLATFORM_AUDIT_EXPORT, PLATFORM_AUDIT_READ

router = APIRouter(tags=["Audit"])
AuditQuery = Annotated[AuditLogListQuery, Query()]
AuditFilter = Annotated[AuditLogFilter, Query()]


@router.get("/audit-logs", dependencies=[Depends(require_permissions(AUDIT_READ))])
async def list_audit_logs(
    query: AuditQuery, service: AuditLogServiceDep
) -> PaginatedResponse[AuditLogPublic]:
    logs, total = await service.list_logs(query)
    return paginated(logs, total, query)


@router.get(
    "/audit-logs/export", dependencies=[Depends(require_permissions(AUDIT_EXPORT))]
)
async def export_audit_logs(
    filters: AuditFilter, service: AuditLogServiceDep, user: CurrentUser
) -> StreamingResponse:
    return xlsx_response(await service.export(filters, user.user_id), "audit-log")


@router.get(
    "/platform/audit-logs",
    dependencies=[Depends(require_platform_permission(PLATFORM_AUDIT_READ))],
)
async def list_platform_audit_logs(
    query: AuditQuery, service: AuditLogServiceDep
) -> PaginatedResponse[AuditLogPublic]:
    logs, total = await service.list_platform_logs(query)
    return paginated(logs, total, query)


@router.get(
    "/platform/audit-logs/export",
    dependencies=[Depends(require_platform_permission(PLATFORM_AUDIT_EXPORT))],
)
async def export_platform_audit_logs(
    filters: AuditFilter, service: AuditLogServiceDep, user: CurrentUser
) -> StreamingResponse:
    file = await service.export_platform(filters, user.user_id)
    return xlsx_response(file, "platform-audit-log")
