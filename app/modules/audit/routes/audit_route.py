from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.core.pagination import paginated
from app.core.responses import PaginatedResponse
from app.modules.audit.constants import AUDIT_READ
from app.modules.audit.dependencies.audit_dependency import AuditServiceDep
from app.modules.audit.schemas.audit_log_schema import AuditLogListQuery, AuditLogPublic
from app.modules.auth.dependencies.auth_dependency import (
    require_permissions,
    require_platform_permission,
)
from app.modules.rbac.constants import PLATFORM_AUDIT_READ

router = APIRouter(tags=["Audit"])
AuditQuery = Annotated[AuditLogListQuery, Query()]


@router.get("/audit-logs", dependencies=[Depends(require_permissions(AUDIT_READ))])
async def list_audit_logs(
    query: AuditQuery, service: AuditServiceDep
) -> PaginatedResponse[AuditLogPublic]:
    logs, total = await service.list_logs(query)
    return paginated([AuditLogPublic.model_validate(log) for log in logs], total, query)


@router.get(
    "/platform/audit-logs",
    dependencies=[Depends(require_platform_permission(PLATFORM_AUDIT_READ))],
)
async def list_platform_audit_logs(
    query: AuditQuery, service: AuditServiceDep
) -> PaginatedResponse[AuditLogPublic]:
    logs, total = await service.list_platform_logs(query)
    return paginated([AuditLogPublic.model_validate(log) for log in logs], total, query)
