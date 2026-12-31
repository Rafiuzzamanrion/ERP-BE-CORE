from uuid import UUID

from app.core.config import settings
from app.core.context import RequestContext, set_context
from app.core.database import session_factory
from app.core.logger import create_logger
from app.core.tenancy import set_tenant
from app.modules.approvals.services.approval_service import ApprovalService
from app.modules.notifications.services.email_service import EmailService
from app.modules.notifications.services.notification_service import NotificationService
from app.modules.tenants.services.tenant_service import TenantService
from app.modules.users.services.user_service import UserService

logger = create_logger("approvals")


async def chase_approvals(_ctx: dict) -> tuple[int, int]:
    """Every half hour. A second run at the same moment finds nothing to do."""
    set_context(RequestContext(request_id="job:chase_approvals"))
    reminded = escalated = 0
    async with session_factory() as session:
        tenant_ids = await TenantService(session).all_ids()
    for tenant_id in tenant_ids:
        try:
            async with session_factory() as session:
                await set_tenant(session, tenant_id)
                counts = await ApprovalService(session).chase()
        except Exception as exc:
            logger.error(
                "chase_approvals_failed",
                tenant_id=str(tenant_id),
                error=type(exc).__name__,
            )
            continue
        reminded += counts[0]
        escalated += counts[1]
    logger.info("approvals_chased", reminded=reminded, escalated=escalated)
    return reminded, escalated


async def send_notification_email(
    _ctx: dict, tenant_id: str, notification_id: str
) -> None:
    async with session_factory() as session:
        await set_tenant(session, UUID(tenant_id))
        notification = await NotificationService(session).get(UUID(notification_id))
        user = await UserService(session).get(notification.user_id)
        await EmailService(session).send(
            "notification",
            user.email,
            name=user.name,
            title=notification.title,
            link=f"{settings.WEB_URL}/app/approvals",
        )
