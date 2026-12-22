from faststream.rabbit import Channel, RabbitBroker

from app.core.config import settings
from app.core.database import session_factory
from app.core.events import EVENTS_EXCHANGE, EventEnvelope, relay_outbox


def create_publisher() -> RabbitBroker:
    # If no queue takes an event, e.g. because the consumer has never run, publishing
    # it fails and it stays in the outbox. By default RabbitMQ drops it silently.
    return RabbitBroker(
        settings.RABBITMQ_URL, default_channel=Channel(on_return_raises=True)
    )


async def relay_events(ctx: dict) -> int:
    """Send events that are waiting in the outbox to RabbitMQ."""
    broker: RabbitBroker = ctx["broker"]

    async def publish(event: EventEnvelope) -> None:
        await broker.publish(
            event,
            exchange=EVENTS_EXCHANGE,
            routing_key=event.type,
            message_id=str(event.id),
            persist=True,
            mandatory=True,
        )

    async with session_factory() as session:
        return await relay_outbox(session, publish)
