"""Nightly cleaning. Every job may run twice, or late, without harm."""

from datetime import timedelta

from app.core.config import settings
from app.core.context import RequestContext, set_context
from app.core.database import session_factory
from app.core.events import delete_old_events
from app.core.logger import create_logger
from app.core.tenancy import set_tenant
from app.core.timezone import utcnow
from app.modules.auth.services.cleanup_service import CleanupService
from app.modules.tenants.services.tenant_service import TenantService
from app.modules.users.services.membership_service import MembershipService

logger = create_logger("cleanup")


async def clean_sign_in_data(_ctx: dict) -> int:
    async with session_factory() as session:
        deleted = await CleanupService(session).delete_expired()
    logger.info("sign_in_data_cleaned", deleted=deleted)
    return deleted


async def clean_events(_ctx: dict) -> int:
    before = utcnow() - timedelta(days=settings.EVENT_RETENTION_DAYS)
    async with session_factory() as session:
        deleted = await delete_old_events(session, before)
    logger.info("events_cleaned", deleted=deleted)
    return deleted


async def expire_invites(_ctx: dict) -> int:
    # Nobody did this, so the audit entries must not name anybody.
    set_context(RequestContext(request_id="job:expire_invites"))
    expired = 0
    async with session_factory() as session:
        for tenant_id in await TenantService(session).all_ids():
            await set_tenant(session, tenant_id)
            expired += await MembershipService(session).expire_invites()
    logger.info("invites_expired", expired=expired)
    return expired
