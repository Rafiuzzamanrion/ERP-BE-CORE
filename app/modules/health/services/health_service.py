import asyncio
from collections.abc import Awaitable

from faststream.rabbit import RabbitBroker
from sqlalchemy import text

from app.core.config import settings
from app.core.database import init_database
from app.core.logger import create_logger
from app.core.queue import worker_is_alive
from app.core.redis import get_redis
from app.modules.health.schemas.health_schema import HealthPublic, Status

logger = create_logger(__name__)
TIMEOUT = 3


async def _database() -> None:
    async with init_database().connect() as connection:
        await connection.execute(text("SELECT 1"))


async def _redis() -> None:
    await get_redis().ping()


async def _rabbitmq() -> None:
    broker = RabbitBroker(settings.RABBITMQ_URL, logger=None)
    try:
        await broker.connect()
        if not await broker.ping(TIMEOUT):
            raise ConnectionError("RabbitMQ did not answer")
    finally:
        await broker.stop()


async def _run(name: str, check: Awaitable[None]) -> Status:
    try:
        await asyncio.wait_for(check, TIMEOUT)
    except Exception as exc:
        # The type only: a connection error can contain the address and user name.
        logger.error("health_check_failed", check=name, error=type(exc).__name__)
        return "error"
    return "ok"


async def check_ready() -> HealthPublic:
    checks = {"database": _database(), "redis": _redis(), "rabbitmq": _rabbitmq()}
    results = await asyncio.gather(*(_run(name, c) for name, c in checks.items()))
    return HealthPublic(
        status="error" if "error" in results else "ok",
        checks=dict(zip(checks, results, strict=True)),
    )


async def check_worker() -> HealthPublic:
    try:
        alive = await worker_is_alive()
    except Exception as exc:
        logger.error("health_check_failed", check="worker", error=type(exc).__name__)
        alive = False
    status: Status = "ok" if alive else "error"
    return HealthPublic(status=status, checks={"worker": status})
