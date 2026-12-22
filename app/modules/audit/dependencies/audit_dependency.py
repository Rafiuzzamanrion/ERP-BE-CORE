from typing import Annotated

from fastapi import Depends

from app.core.dependencies import DbSession
from app.modules.audit.services.audit_service import AuditService


def get_audit_service(session: DbSession) -> AuditService:
    return AuditService(session)


AuditServiceDep = Annotated[AuditService, Depends(get_audit_service)]
