"""Background jobs. The rest of the app uses only this file, so arq can be swapped."""

from arq import create_pool, cron, func
from arq.connections import ArqRedis, RedisSettings
from arq.cron import CronJob

from app.core.config import settings
from app.core.redis import get_redis

QUEUE_NAME = "erp:jobs"
HEARTBEAT_KEY = "erp:worker:heartbeat"
HEARTBEAT_SECONDS = 15
# Long enough that a short pause of the worker does not look like an outage.
HEARTBEAT_TTL = 60
NIGHTLY_TIMEOUT = 10 * 60

_pool: ArqRedis | None = None


def redis_settings() -> RedisSettings:
    redis = RedisSettings.from_dsn(settings.REDIS_URL)
    redis.conn_timeout = 5  # arq's own default is one second
    return redis


async def enqueue_job(name: str, *args) -> None:
    """Run the job function called `name` in the worker. Arguments: ids, not secrets."""
    global _pool
    if _pool is None:
        _pool = await create_pool(redis_settings(), default_queue_name=QUEUE_NAME)
    await _pool.enqueue_job(name, *args)


async def close_queue() -> None:
    global _pool
    if _pool is not None:
        await _pool.aclose()
        _pool = None


def long_job(job, minutes: int):
    """A job that may take longer than an email."""
    return func(job, timeout=minutes * 60)


def every_seconds(job, seconds: int) -> CronJob:
    return cron(job, second=set(range(0, 60, seconds)), run_at_startup=True)


def every_minutes(job, minutes: int) -> CronJob:
    return cron(job, minute=set(range(0, 60, minutes)))


def every_night(job, minute: int) -> CronJob:
    """At 2 in the night, in the time zone of the worker."""
    return cron(job, hour=2, minute=minute, timeout=NIGHTLY_TIMEOUT)


def every_morning(job, hour: int) -> CronJob:
    """Once a day, in the time zone of the worker."""
    return cron(job, hour=hour, minute=0, timeout=NIGHTLY_TIMEOUT)


def every_day_at(job, hour: int, minute: int) -> CronJob:
    """In the time zone of the worker."""
    return cron(job, hour=hour, minute=minute, timeout=NIGHTLY_TIMEOUT)


async def heartbeat(_ctx: dict) -> None:
    """A cron job, so it stops when jobs stop running, not only when the worker dies."""
    await get_redis().set(HEARTBEAT_KEY, "alive", ex=HEARTBEAT_TTL)


async def worker_is_alive() -> bool:
    return bool(await get_redis().exists(HEARTBEAT_KEY))
