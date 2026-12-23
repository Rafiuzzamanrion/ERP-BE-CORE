"""The health check of the consumer's container: is it listening to every queue?

    python -m app.ops.check_consumer

A process that runs but lost its queues would look healthy to Docker otherwise.
"""

import asyncio
import sys

import aio_pika
from aio_pika.exceptions import ChannelClosed

from app.core.config import settings


def queue_names() -> list[str]:
    from app.consumer import broker

    return [subscriber.queue.name for subscriber in broker.subscribers]


async def unattended(names: list[str]) -> list[str]:
    """The queues that nobody listens to."""
    found = []
    connection = await aio_pika.connect(settings.RABBITMQ_URL, timeout=5)
    async with connection:
        for name in names:
            # RabbitMQ closes the channel when the queue does not exist.
            channel = await connection.channel()
            try:
                queue = await channel.declare_queue(name, passive=True)
            except ChannelClosed:
                found.append(name)
                continue
            if not queue.declaration_result.consumer_count:
                found.append(name)
    return found


def main() -> int:
    missing = asyncio.run(unattended(queue_names()))
    if missing:
        print("Nobody listens to: " + ", ".join(missing))
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
