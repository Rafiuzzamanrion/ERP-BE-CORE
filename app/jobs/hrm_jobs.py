from app.core.context import RequestContext, set_context
from app.core.database import session_factory
from app.core.logger import create_logger
from app.core.tenancy import set_tenant
from app.core.timezone import today
from app.modules.hrm_core.constants import MODULE
from app.modules.hrm_core.services.reminder_service import ReminderService
from app.modules.tenants.services.tenant_service import TenantService

logger = create_logger("hrm")


async def remind_expiring_documents(_ctx: dict) -> int:
    """Every morning. A second run on the same day sends nothing."""
    set_context(RequestContext(request_id="job:remind_expiring_documents"))
    reminded = 0
    async with session_factory() as session:
        tenant_ids = await TenantService(session).ids_with_module(MODULE)
    for tenant_id in tenant_ids:
        try:
            # A session each, so that one company's problem stays with that company.
            async with session_factory() as session:
                await set_tenant(session, tenant_id)
                reminded += await ReminderService(session).send_due(today())
        except Exception as exc:
            logger.error(
                "document_reminders_failed",
                tenant_id=str(tenant_id),
                error=type(exc).__name__,
            )
    logger.info("document_reminders_sent", documents=reminded)
    return reminded
