"""What HRM does when the approvers have decided."""

from uuid import UUID

from faststream import AckPolicy
from faststream.rabbit import RabbitRouter
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext, set_context
from app.core.database import session_factory
from app.core.events import (
    EVENTS_EXCHANGE,
    EventEnvelope,
    consume_once,
    event_queue,
    with_retries,
)
from app.core.tenancy import set_tenant
from app.modules.approvals.events import (
    ANY_REQUEST_EVENT,
    REQUEST_APPROVED,
    REQUEST_REJECTED,
    REQUEST_WITHDRAWN,
)
from app.modules.hrm_core.constants import LifecycleStatus
from app.modules.hrm_core.services.lifecycle_service import (
    SUBJECT_PREFIX,
    LifecycleService,
)

router = RabbitRouter()
CLOSE_ACTION = "hrm.close-lifecycle-action"
OUTCOMES = {
    REQUEST_APPROVED: LifecycleStatus.APPROVED,
    REQUEST_REJECTED: LifecycleStatus.REJECTED,
    REQUEST_WITHDRAWN: LifecycleStatus.CANCELLED,
}


@router.subscriber(
    event_queue(CLOSE_ACTION, ANY_REQUEST_EVENT),
    EVENTS_EXCHANGE,
    ack_policy=AckPolicy.REJECT_ON_ERROR,
)
@with_retries
async def on_decision(event: EventEnvelope) -> None:
    async with session_factory() as session:
        await close_action(session, event)


async def close_action(session: AsyncSession, event: EventEnvelope) -> None:
    status = OUTCOMES.get(event.type)
    if status is None or not event.payload["subject_type"].startswith(SUBJECT_PREFIX):
        return
    set_context(RequestContext(request_id=f"event:{event.id}"))
    await set_tenant(session, event.tenant_id)
    service = LifecycleService(session)
    action_id = UUID(event.payload["subject_id"])
    async with consume_once(session, event, CLOSE_ACTION) as is_new:
        if is_new:
            await service.close(action_id, status)
    # Its own transaction: when it fails, the decision is still kept. The nightly job
    # tries again.
    if status is LifecycleStatus.APPROVED:
        await service.apply(action_id)
