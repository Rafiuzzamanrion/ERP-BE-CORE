"""Consumers of this module's events."""

from uuid import UUID

from faststream import AckPolicy
from faststream.rabbit import RabbitRouter
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import session_factory
from app.core.events import (
    EVENTS_EXCHANGE,
    EventEnvelope,
    consume_once,
    event_queue,
    with_retries,
)
from app.core.tenancy import set_tenant
from app.modules.auth.constants import LinkPurpose
from app.modules.auth.services.link_service import LinkService
from app.modules.notifications.services.email_service import EmailService
from app.modules.tenants.services.tenant_service import TenantService
from app.modules.users.constants import MembershipStatus
from app.modules.users.events import USER_INVITED
from app.modules.users.services.membership_service import MembershipService

router = RabbitRouter()
SEND_INVITE = "users.send-invite-email"


@router.subscriber(
    event_queue(SEND_INVITE, USER_INVITED),
    EVENTS_EXCHANGE,
    ack_policy=AckPolicy.REJECT_ON_ERROR,
)
@with_retries
async def on_user_invited(event: EventEnvelope) -> None:
    async with session_factory() as session:
        await send_invite_email(session, event)


async def send_invite_email(session: AsyncSession, event: EventEnvelope) -> None:
    await set_tenant(session, event.tenant_id)
    async with consume_once(session, event, SEND_INVITE) as is_new:
        if not is_new:
            return
        membership = await MembershipService(session).get(
            UUID(event.payload["membership_id"])
        )
        if membership.status is not MembershipStatus.INVITED:
            return
        tenant = await TenantService(session).get(membership.tenant_id)
        link = await LinkService(session).create(
            LinkPurpose.INVITE, membership.user_id, membership.tenant_id
        )
        await EmailService(session).send(
            "user_invited",
            membership.user.email,
            name=membership.user.name,
            company=tenant.name,
            link=link,
        )
