import asyncio
from datetime import timedelta
from uuid import uuid4

import pytest
from faststream import AckPolicy
from faststream.rabbit import (
    ExchangeType,
    RabbitBroker,
    RabbitExchange,
    RabbitQueue,
    TestRabbitBroker,
)
from sqlalchemy import select, text

from app.consumer import broker
from app.consumer import start as start_consumer
from app.core import events
from app.core.config import settings
from app.core.database import on_commit, session_factory, transaction
from app.core.events import (
    EventEnvelope,
    OutboxEvent,
    consume_once,
    event_queue,
    publish_event,
    relay_outbox,
    with_retries,
)
from app.core.timezone import utcnow
from app.jobs.outbox_jobs import create_publisher, relay_events
from tests.factories import create_member, create_tenant


def envelope(**changes) -> EventEnvelope:
    values = {
        "id": uuid4(),
        "type": "test",
        "tenant_id": None,
        "occurred_at": utcnow(),
        "payload": {},
    }
    return EventEnvelope(**(values | changes))


async def test_an_event_is_saved_only_with_its_change(session):
    with pytest.raises(ZeroDivisionError):
        async with transaction(session):
            publish_event(session, "test", {}, None)
            await session.flush()
            _ = 1 / 0
    assert await session.scalar(text("SELECT count(*) FROM outbox_events")) == 0


async def test_relay_sends_each_event_once(session):
    async with transaction(session):
        for number in range(3):
            publish_event(session, "test", {"number": number}, None)
    sent = []

    async def publish(event):
        sent.append(event.payload["number"])

    assert await relay_outbox(session, publish) == 3
    assert await relay_outbox(session, publish) == 0
    assert sent == [0, 1, 2]


async def test_one_failing_event_does_not_stop_the_others(session, monkeypatch):
    async with transaction(session):
        for name in ("bad", "good"):
            publish_event(session, name, {}, None)

    async def publish(event):
        if event.type == "bad":
            raise ConnectionError

    assert await relay_outbox(session, publish) == 1
    bad = await session.scalar(select(OutboxEvent).where(OutboxEvent.type == "bad"))
    assert bad.attempts == 1
    assert bad.next_attempt_at > utcnow()
    # It waits for its next attempt, then goes out.
    assert await relay_outbox(session, publish) == 0
    later = utcnow() + timedelta(minutes=10)
    monkeypatch.setattr("app.core.events.utcnow", lambda: later)

    async def succeed(_event):
        return None

    assert await relay_outbox(session, succeed) == 1


async def test_consume_once(session):
    event = envelope()
    results = []
    for consumer in ("a", "a", "b"):
        async with consume_once(session, event, consumer) as is_new:
            results.append(is_new)
    assert results == [True, False, True]


async def test_a_failed_handler_gets_the_event_again(session):
    event = envelope()
    with pytest.raises(ZeroDivisionError):
        async with consume_once(session, event, "a"):
            _ = 1 / 0
    async with consume_once(session, event, "a") as is_new:
        assert is_new


async def test_invite_goes_from_the_outbox_to_an_email(client, outbox):
    """The whole path, with RabbitMQ replaced by an in-memory broker."""
    owner = await create_member(await create_tenant())
    await client.post(
        "/api/v1/users/invite",
        json={"email": "new@example.com", "name": "New"},
        headers=owner.headers,
    )
    async with TestRabbitBroker(broker) as memory:
        assert await relay_events({"broker": memory}) == 1
    assert [message.to for message in outbox] == ["new@example.com"]


async def test_an_event_that_no_queue_takes_stays_in_the_outbox(session):
    """Against the real RabbitMQ: otherwise the event would be lost silently."""
    async with transaction(session):
        publish_event(session, f"nobody.listens.{uuid4()}", {}, None)
    async with create_publisher() as broker:
        assert await relay_events({"broker": broker}) == 0
    async with session_factory() as fresh:
        waiting = await fresh.scalar(text("SELECT attempts FROM outbox_events"))
    assert waiting == 1


async def test_a_failing_event_is_retried_then_parked(monkeypatch):
    """Against the real RabbitMQ. Its own queues, so a running consumer is not touched."""
    name = f"test.{uuid4()}"
    dead_exchange = RabbitExchange(f"{name}.dead", type=ExchangeType.TOPIC)
    dead_queue = RabbitQueue(f"{name}.dead", routing_key="#")
    monkeypatch.setattr(events, "DEAD_LETTER_EXCHANGE", dead_exchange)
    monkeypatch.setattr(events, "RETRY_DELAYS", (0, 0))
    attempts = []
    real = RabbitBroker(settings.RABBITMQ_URL, logger=None)
    queue = event_queue(name, "test")

    @real.subscriber(queue, ack_policy=AckPolicy.REJECT_ON_ERROR)
    @with_retries
    async def handler(event: EventEnvelope) -> None:
        attempts.append(event.id)
        raise ConnectionError

    event = envelope()
    async with real:
        exchange = await real.declare_exchange(dead_exchange)
        parked = await real.declare_queue(dead_queue)
        await parked.bind(exchange, routing_key="#")
        await real.start()
        await real.publish(event, queue=name)
        for body in (None, b"not an event"):
            if body:
                await real.publish(body, queue=name)
            message = None
            for _ in range(50):
                if message := await parked.get(no_ack=True, fail=False):
                    break
                await asyncio.sleep(0.1)
            assert message is not None, "The message was not parked"
        await asyncio.sleep(0.3)
        assert attempts == [event.id] * 3
        await (await real.declare_queue(queue)).delete(if_unused=False, if_empty=False)
        await parked.delete(if_unused=False, if_empty=False)
        await exchange.delete()


async def test_the_consumer_declares_the_dead_letter_queue(monkeypatch):
    monkeypatch.setattr("app.consumer.init_database", lambda: None)
    await start_consumer()
    await broker.stop()


async def test_on_commit_runs_after_the_commit_only(session):
    ran = []

    async def note():
        ran.append("ran")

    with pytest.raises(RuntimeError):
        on_commit(session, note)
    with pytest.raises(ZeroDivisionError):
        async with transaction(session):
            on_commit(session, note)
            _ = 1 / 0
    assert ran == []
    async with transaction(session):
        async with transaction(session):
            on_commit(session, note)
        assert ran == []
    assert ran == ["ran"]
