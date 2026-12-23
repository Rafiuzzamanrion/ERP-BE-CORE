"""Tells the platform owners when events get stuck (ADR-032).

Whether the site answers at all is for the uptime monitor outside: a server that is
down cannot report itself.
"""

from datetime import timedelta

from faststream.rabbit import RabbitBroker

from app.core import events
from app.core.config import settings
from app.core.database import session_factory, transaction
from app.core.logger import create_logger
from app.core.redis import get_redis
from app.core.timezone import utcnow
from app.modules.notifications.services.email_service import EmailService
from app.modules.notifications.services.notification_service import (
    PlatformNotificationService,
)
from app.modules.rbac.services.rbac_service import RbacService
from app.modules.users.services.user_service import UserService

logger = create_logger("monitoring")

# The relay runs every 5 seconds, so an event this old has a problem.
WAITING_AFTER = timedelta(minutes=5)
# As long as a problem lasts and does not grow, it is reported once a day.
REPEAT_AFTER = 24 * 60 * 60

MESSAGES = {
    "dead_messages": (
        "{count} failed event(s) are waiting for a person",
        "They failed four times and are parked in the queue erp.dead. Something that "
        "should have happened, such as an email, has not.",
    ),
    "waiting_events": (
        "{count} event(s) cannot be sent",
        "They have waited for more than five minutes. RabbitMQ may be down.",
    ),
}


async def _count_dead(broker: RabbitBroker) -> int:
    queue = await broker.declare_queue(events.DEAD_LETTER_QUEUE)
    # Asked again, because the broker remembers the first answer.
    return (await queue.declare()).message_count or 0


async def _is_news(name: str, count: int) -> bool:
    """Whether this problem is new, has grown, or was reported long ago."""
    key = f"erp:alert:{name}"
    if count == 0:
        await get_redis().delete(key)
        return False
    if count <= int(await get_redis().get(key) or 0):
        return False
    await get_redis().set(key, count, ex=REPEAT_AFTER)
    return True


async def _tell_owners(name: str, count: int) -> None:
    title, body = MESSAGES[name]
    title = title.format(count=count)
    async with session_factory() as session:
        owner_ids = await RbacService(session).platform_owner_ids()
        owners = (await UserService(session).get_many(owner_ids)).values()
        async with transaction(session):
            for owner in owners:
                await PlatformNotificationService(session).notify(
                    owner.id, type="platform.queues", title=title, body=body
                )
        for owner in owners:
            try:
                await EmailService(session).send(
                    "platform_alert",
                    owner.email,
                    name=owner.name,
                    title=title,
                    body=body,
                    link=settings.WEB_URL,
                )
            except Exception as exc:
                # The others must still hear about it.
                logger.error("alert_email_failed", error=type(exc).__name__)


async def check_queues(ctx: dict) -> list[str]:
    """Returns the problems that were reported."""
    async with session_factory() as session:
        waiting = await events.count_waiting(session, utcnow() - WAITING_AFTER)
    counts = {
        "dead_messages": await _count_dead(ctx["broker"]),
        "waiting_events": waiting,
    }
    reported = []
    for name, count in counts.items():
        if await _is_news(name, count):
            logger.error("events_stuck", problem=name, count=count)
            await _tell_owners(name, count)
            reported.append(name)
    return reported
