from app.core.base_repository import BaseRepository
from app.modules.audit.models.audit_log_model import AuditLog, PlatformAuditLog


class AuditLogRepository(BaseRepository[AuditLog]):
    model = AuditLog


class PlatformAuditLogRepository(BaseRepository[PlatformAuditLog]):
    model = PlatformAuditLog
