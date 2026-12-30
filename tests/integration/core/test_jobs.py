from sqlalchemy import text

from app.core import queue
from app.core.config import Environment, settings
from app.core.redis import close_redis, get_redis
from app.jobs import worker
from app.modules.rbac.constants import PlatformRole
from app.modules.rbac.services.rbac_service import RbacService
from app.ops.create_platform_owner import run
from app.seeds import run as seeds
from app.seeds.dev_accounts import PLATFORM_OWNER, seed_dev_accounts
from tests.factories import create_user


async def test_jobs_are_queued_in_redis():
    await queue.enqueue_job("send_two_factor_code", "some-id")
    assert await get_redis().zcard(queue.QUEUE_NAME) == 1
    await queue.close_queue()
    await queue.close_queue()


async def test_the_worker_starts_and_stops(monkeypatch):
    closed = []

    async def close():
        closed.append(True)

    monkeypatch.setattr(worker, "init_database", lambda: None)
    monkeypatch.setattr(worker, "close_connections", close)
    ctx = {}
    await worker.on_startup(ctx)
    assert await ctx["broker"].ping(3)
    await worker.on_shutdown(ctx)
    assert closed


async def test_the_heartbeat_outlives_a_short_pause():
    assert not await queue.worker_is_alive()
    await queue.heartbeat({})
    assert await queue.worker_is_alive()
    assert await get_redis().ttl(queue.HEARTBEAT_KEY) > 3 * queue.HEARTBEAT_SECONDS


async def test_connections_can_be_closed_twice():
    await get_redis().ping()
    await close_redis()
    await close_redis()


async def test_dev_accounts(session):
    for _ in range(2):
        await seed_dev_accounts(session)
    assert await session.scalar(text("SELECT count(*) FROM users")) == 6
    assert await session.scalar(text("SELECT count(*) FROM tenants")) == 2
    # Seeding again after tenants exist brings their roles up to date.
    await seeds.seed(session)
    role = await session.scalar(
        text("SELECT role FROM platform_staff JOIN users ON users.id = user_id")
    )
    assert (role, PLATFORM_OWNER) == ("platform_owner", "platform@dev.example.com")


async def test_the_seed_command(monkeypatch):
    async def nothing():
        return None

    monkeypatch.setattr(seeds, "close_connections", nothing)
    # The sample company has its own tests.
    monkeypatch.setattr(seeds, "seed_dev_hrm", lambda _session: nothing())
    await seeds.main(dev=False)
    await seeds.main(dev=True)
    monkeypatch.setattr(settings, "ENVIRONMENT", Environment.PRODUCTION)
    try:
        await seeds.main(dev=True)
    except SystemExit as exc:
        assert "local" in str(exc)
    else:
        raise AssertionError("Dev accounts must be refused in production")


async def test_create_platform_owner(session, outbox):
    email = "boss@example.com"
    message = await run(session, email, "Boss", confirm=False)
    assert message.startswith("Would create")
    assert await session.scalar(text("SELECT count(*) FROM users")) == 0

    # The name can be left out, and changed later under "My account".
    await run(session, email, None, confirm=True)
    assert outbox[0].to == email
    assert await session.scalar(text("SELECT name FROM users")) == "boss"

    existing = await create_user()
    message = await run(session, existing.email, "X", confirm=False)
    assert message.startswith("Would promote")
    await run(session, existing.email, "X", confirm=True)
    role = await RbacService(session).get_platform_role(existing.id)
    assert role is PlatformRole.OWNER
