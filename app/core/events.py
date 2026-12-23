"""Module events: transactional outbox -> RabbitMQ -> idempotent consumers (ADR-008).

A service calls `publish_event` inside its transaction, so the event is saved if and
only if the change is. The relay job sends saved events to RabbitMQ at least once, and
`consume_once` makes a second delivery harmless.
"""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from functools import wraps
from uuid import UUID

from faststream.rabbit import ExchangeType, RabbitExchange, RabbitQueue
from faststream.rabbit.schemas.queue import QueueType
from pydantic import BaseModel
from sqlalchemy import Index, String, UniqueConstraint, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base_model import Base
from app.core.database import transaction
from app.core.logger import create_logger
from app.core.timezone import utcnow

logger = create_logger(__name__)

EVENTS_EXCHANGE = RabbitExchange("erp.events", type=ExchangeType.TOPIC, durable=True)
DEAD_LETTER_EXCHANGE = RabbitExchange("erp.dead", type=ExchangeType.TOPIC, durable=True)
DEAD_LETTER_QUEUE = RabbitQueue("erp.dead", durable=True, routing_key="#")
# Seconds between a consumer's attempts. After the last one the message is parked.
RETRY_DELAYS = (1, 5, 15)
# How often a message may come back because its consumer died while handling it.
MAX_DELIVERIES = 5
RELAY_BATCH = 100
MAX_BACKOFF = timedelta(minutes=5)


class OutboxEvent(Base):
    """Platform table (no RLS): the relay reads the events of every tenant."""

    __tablename__ = "outbox_events"
    __table_args__ = (
        Index(
            "ix_outbox_events_pending",
            "next_attempt_at",
            postgresql_where="published_at IS NULL",
        ),
    )

    type: Mapped[str] = mapped_column(String(120))
    tenant_id: Mapped[UUID | None]
    payload: Mapped[dict]
    published_at: Mapped[datetime | None]
    attempts: Mapped[int] = mapped_column(default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(default=utcnow)


class ProcessedEvent(Base):
    """Which consumer has already handled which event."""

    __tablename__ = "processed_events"
    __table_args__ = (UniqueConstraint("event_id", "consumer"),)

    event_id: Mapped[UUID]
    consumer: Mapped[str] = mapped_column(String(120))


class EventEnvelope(BaseModel):
    """What travels through RabbitMQ. Payloads hold ids, never secrets."""

    id: UUID
    type: str
    tenant_id: UUID | None
    occurred_at: datetime
    payload: dict


type Publish = Callable[[EventEnvelope], Awaitable[None]]
type Handler = Callable[[EventEnvelope], Awaitable[None]]


def with_retries(handler: Handler) -> Handler:
    """Try again after a pause. Use with `AckPolicy.REJECT_ON_ERROR`.

    Handing the message back to RabbitMQ instead (NACK_ON_ERROR) would repeat it at once
    and without end: RabbitMQ 4 does not count that towards `x-delivery-limit`.
    """

    @wraps(handler)
    async def run(event: EventEnvelope) -> None:
        for delay in (*RETRY_DELAYS, None):
            try:
                return await handler(event)
            except Exception as exc:
                logger.warning(
                    "event_handler_failed",
                    event_id=str(event.id),
                    type=event.type,
                    error=repr(exc),
                    parked=delay is None,
                )
                if delay is None:
                    raise
            await asyncio.sleep(delay)

    return run


def event_queue(name: str, event_type: str) -> RabbitQueue:
    """A durable queue. Messages that are rejected go to erp.dead."""
    return RabbitQueue(
        name,
        queue_type=QueueType.QUORUM,
        durable=True,
        routing_key=event_type,
        arguments={
            "x-delivery-limit": MAX_DELIVERIES,
            "x-dead-letter-exchange": DEAD_LETTER_EXCHANGE.name,
        },
    )


def publish_event(
    session: AsyncSession, event_type: str, payload: dict, tenant_id: UUID | None
) -> None:
    session.add(OutboxEvent(type=event_type, payload=payload, tenant_id=tenant_id))


async def relay_outbox(session: AsyncSession, publish: Publish) -> int:
    """Send waiting events. Safe to run in parallel: rows are locked and skipped."""
    sent = 0
    async with transaction(session):
        events = await session.scalars(
            select(OutboxEvent)
            .where(
                OutboxEvent.published_at.is_(None),
                OutboxEvent.next_attempt_at <= utcnow(),
            )
            .order_by(OutboxEvent.id)
            .limit(RELAY_BATCH)
            .with_for_update(skip_locked=True)
        )
        for event in events:
            envelope = EventEnvelope(
                id=event.id,
                type=event.type,
                tenant_id=event.tenant_id,
                occurred_at=event.created_at,
                payload=event.payload,
            )
            event.attempts += 1
            try:
                await publish(envelope)
            except Exception as exc:
                # One bad event must not hold up the others, so try it again later.
                backoff = timedelta(seconds=2 ** min(event.attempts, 10))
                event.next_attempt_at = utcnow() + min(backoff, MAX_BACKOFF)
                logger.warning(
                    "event_publish_failed",
                    event_id=str(event.id),
                    type=event.type,
                    attempts=event.attempts,
                    error=repr(exc),
                )
            else:
                event.published_at = utcnow()
                sent += 1
    return sent


async def count_waiting(session: AsyncSession, before: datetime) -> int:
    """Events from before that moment that have not reached RabbitMQ."""
    statement = select(func.count()).where(
        OutboxEvent.published_at.is_(None), OutboxEvent.created_at < before
    )
    return await session.scalar(statement) or 0


async def delete_old_events(session: AsyncSession, before: datetime) -> int:
    """Forget events that were sent, and marks of events that were handled."""
    async with transaction(session):
        deleted = 0
        for statement in (
            delete(OutboxEvent).where(OutboxEvent.published_at < before),
            delete(ProcessedEvent).where(ProcessedEvent.created_at < before),
        ):
            deleted += (await session.execute(statement)).rowcount
    return deleted


@asynccontextmanager
async def consume_once(
    session: AsyncSession, event: EventEnvelope, consumer: str
) -> AsyncIterator[bool]:
    """Yield True the first time this consumer sees the event, else False.

    The mark is saved in the same transaction as the handler's own changes: if the
    handler fails, neither is kept and the redelivery starts clean.
    """
    async with transaction(session):
        inserted = await session.scalar(
            insert(ProcessedEvent)
            .values(event_id=event.id, consumer=consumer)
            .on_conflict_do_nothing()
            .returning(ProcessedEvent.id)
        )
        if inserted is None:
            logger.info("event_already_processed", event_id=str(event.id))
        yield inserted is not None
