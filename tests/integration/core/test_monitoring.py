"""The alert about parked messages and events that do not go out (ADR-032)."""

from datetime import timedelta
from uuid import uuid4

import pytest
from faststream.rabbit import RabbitQueue

from app.core import events
from app.core.events import OutboxEvent
from app.core.redis import get_redis
from app.core.timezone import utcnow
from app.jobs import monitoring_jobs, worker
from app.jobs.monitoring_jobs import check_queues
from app.jobs.outbox_jobs import create_publisher
from app.modules.rbac.constants import PlatformRole
from app.modules.users.handlers import SEND_INVITE
from app.ops import check_consumer
from tests.factories import create_member, create_staff, create_tenant

INBOX = "/api/v1/platform/notifications"


@pytest.fixture
async def ctx(monkeypatch):
    """The real RabbitMQ, with a queue of its own instead of erp.dead."""
    queue = RabbitQueue(f"test.{uuid4()}.dead", durable=True)
    monkeypatch.setattr(events, "DEAD_LETTER_QUEUE", queue)
    async with create_publisher() as broker:
        yield {"broker": broker}
        await (await broker.declare_queue(queue)).delete(
            if_unused=False, if_empty=False
        )


async def park(ctx, count: int = 1) -> None:
    await ctx["broker"].declare_queue(events.DEAD_LETTER_QUEUE)
    for _ in range(count):
        await ctx["broker"].publish(b"x", queue=events.DEAD_LETTER_QUEUE.name)


async def inbox(client, member) -> list[dict]:
    response = await client.get(INBOX, headers=member.headers)
    assert response.is_success, response.text
    return response.json()["data"]


async def test_nothing_waiting_means_no_alert(ctx, session, outbox):
    await create_staff()
    # An event of a moment ago is only on its way.
    session.add(OutboxEvent(type="x", payload={}))
    await session.commit()
    assert await check_queues(ctx) == []
    assert outbox == []


async def test_owners_hear_about_parked_messages(ctx, client, outbox):
    boss = await create_staff()
    support = await create_staff(PlatformRole.SUPPORT)
    await park(ctx)
    assert await check_queues(ctx) == ["dead_messages"]
    (item,) = await inbox(client, boss)
    assert item["type"] == "platform.queues"
    assert "1" in item["title"]
    assert item["tenant_id"] is None
    assert await inbox(client, support) == []
    assert [mail.to for mail in outbox] == [boss.email]


async def test_it_repeats_only_when_the_queue_grows(ctx, client, outbox):
    await create_staff()
    await park(ctx)
    await check_queues(ctx)
    assert await check_queues(ctx) == []
    await park(ctx)
    assert await check_queues(ctx) == ["dead_messages"]
    assert len(outbox) == 2
    # Still there a day later: say so again.
    await get_redis().delete(*await get_redis().keys("erp:alert:*"))
    assert await check_queues(ctx) == ["dead_messages"]


async def test_an_emptied_queue_starts_afresh(ctx):
    await create_staff()
    await park(ctx, 2)
    await check_queues(ctx)
    queue = await ctx["broker"].declare_queue(events.DEAD_LETTER_QUEUE)
    await queue.purge()
    assert await check_queues(ctx) == []
    await park(ctx)
    assert await check_queues(ctx) == ["dead_messages"]


async def test_owners_hear_about_events_that_do_not_go_out(ctx, session, outbox):
    await create_staff()
    old = utcnow() - timedelta(hours=1)
    session.add(OutboxEvent(type="x", payload={}, created_at=old))
    session.add(OutboxEvent(type="x", payload={}, created_at=old, published_at=old))
    await session.commit()
    assert await check_queues(ctx) == ["waiting_events"]
    assert "1 " in outbox[0].subject


async def test_one_failing_email_does_not_stop_the_others(
    ctx, client, outbox, monkeypatch
):
    bosses = [await create_staff(), await create_staff()]
    await park(ctx)
    real = monitoring_jobs.EmailService.send

    async def send(self, key, to, **values):
        if to == bosses[0].email:
            raise ConnectionError
        await real(self, key, to, **values)

    monkeypatch.setattr(monitoring_jobs.EmailService, "send", send)
    await check_queues(ctx)
    assert [mail.to for mail in outbox] == [bosses[1].email]
    for boss in bosses:
        assert len(await inbox(client, boss)) == 1


async def test_reading_platform_notifications(ctx, client):
    boss, other = await create_staff(), await create_staff()
    await park(ctx)
    await check_queues(ctx)
    count = f"{INBOX}/unread-count"
    (item,) = await inbox(client, boss)
    response = await client.post(f"{INBOX}/{item['id']}/read", headers=other.headers)
    assert response.json()["code"] == "NOT_FOUND"
    response = await client.post(f"{INBOX}/{item['id']}/read", headers=boss.headers)
    assert response.json()["data"]["read_at"]
    for member, unread in ((boss, 0), (other, 1)):
        response = await client.get(count, headers=member.headers)
        assert response.json()["data"]["unread"] == unread
    await client.post(f"{INBOX}/read-all", headers=other.headers)
    response = await client.get(count, headers=other.headers)
    assert response.json()["data"]["unread"] == 0


async def test_companies_have_no_platform_inbox(client):
    owner = await create_member(await create_tenant())
    for method, path in (("GET", ""), ("GET", "/unread-count"), ("POST", "/read-all")):
        response = await client.request(method, INBOX + path, headers=owner.headers)
        assert response.json()["code"] == "FORBIDDEN"


def test_the_worker_checks_the_queues():
    jobs = [job.coroutine.__name__ for job in worker.WorkerSettings.cron_jobs]
    assert "check_queues" in jobs


async def test_the_consumer_check_wants_a_listener_on_every_queue(ctx):
    connection = await ctx["broker"].connect()
    channel = await connection.channel()
    names = [f"test.{uuid4()}" for _ in range(2)]
    first, second = [await channel.declare_queue(n, durable=True) for n in names]
    try:
        await first.consume(lambda message: None)
        # A queue that does not exist has nobody listening either.
        found = await check_consumer.unattended([*names, "missing"])
        assert found == [second.name, "missing"]
    finally:
        for queue in (first, second):
            await queue.delete(if_unused=False, if_empty=False)


def test_the_consumer_check_knows_the_real_queues():
    assert SEND_INVITE in check_consumer.queue_names()
