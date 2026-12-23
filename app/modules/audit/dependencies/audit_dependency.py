from typing import Annotated

from fastapi import Depends

from app.core.dependencies import DbSession
from app.modules.audit.services.audit_log_service import AuditLogService


def get_audit_log_service(session: DbSession) -> AuditLogService:
    return AuditLogService(session)


AuditLogServiceDep = Annotated[AuditLogService, Depends(get_audit_log_service)]
