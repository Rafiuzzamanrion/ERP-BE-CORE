from collections.abc import Awaitable, Callable
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext, set_context
from app.core.database import session_factory
from app.core.logger import create_logger
from app.core.tenancy import set_tenant
from app.core.timezone import today
from app.modules.hrm_core.constants import MODULE
from app.modules.hrm_core.services.due_reminder_service import DueReminderService
from app.modules.hrm_core.services.import_service import ImportService
from app.modules.hrm_core.services.lifecycle_service import LifecycleService
from app.modules.hrm_core.services.reminder_service import ReminderService
from app.modules.tenants.services.tenant_service import TenantService

logger = create_logger("hrm")


async def _for_each_company(
    name: str, work: Callable[[AsyncSession], Awaitable[int]]
) -> int:
    set_context(RequestContext(request_id=f"job:{name}"))
    done = 0
    async with session_factory() as session:
        tenant_ids = await TenantService(session).ids_with_module(MODULE)
    for tenant_id in tenant_ids:
        try:
            # A session each, so that one company's problem stays with that company.
            async with session_factory() as session:
                await set_tenant(session, tenant_id)
                done += await work(session)
        except Exception as exc:
            logger.error(
                f"{name}_failed", tenant_id=str(tenant_id), error=type(exc).__name__
            )
    logger.info(f"{name}_done", count=done)
    return done


async def remind_expiring_documents(_ctx: dict) -> int:
    """Every morning. A second run on the same day sends nothing."""
    return await _for_each_company(
        "remind_expiring_documents",
        lambda session: ReminderService(session).send_due(today()),
    )


async def remind_due_lifecycle(_ctx: dict) -> int:
    """Every morning. A second run on the same day sends nothing."""
    return await _for_each_company(
        "remind_due_lifecycle",
        lambda session: DueReminderService(session).send_due(today()),
    )


async def apply_lifecycle_actions(_ctx: dict) -> int:
    """Just after midnight. What is applied already is not applied again."""
    return await _for_each_company(
        "apply_lifecycle_actions",
        lambda session: LifecycleService(session).apply_due(),
    )


async def clean_employee_imports(_ctx: dict) -> int:
    """Every night: files that are too old, and imports that never finished."""
    return await _for_each_company(
        "clean_employee_imports",
        lambda session: ImportService(session).clean(),
    )


async def import_employees(
    _ctx: dict, tenant_id: str, import_id: str, user_id: str
) -> int:
    """All rows or none, so it may run twice."""
    set_context(
        RequestContext(request_id=f"job:import:{import_id}", actor_id=UUID(user_id))
    )
    async with session_factory() as session:
        await set_tenant(session, UUID(tenant_id))
        return await ImportService(session).run(UUID(import_id), UUID(user_id))
