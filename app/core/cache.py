import json
from typing import Any

from app.core.redis import get_redis

PREFIX = "erp:cache:"


async def cache_get(key: str) -> Any | None:
    raw = await get_redis().get(PREFIX + key)
    return None if raw is None else json.loads(raw)


async def cache_set(key: str, value: Any, ttl_seconds: int) -> None:
    await get_redis().set(PREFIX + key, json.dumps(value), ex=ttl_seconds)


async def get_version(key: str) -> int:
    return int(await get_redis().get(f"{PREFIX}version:{key}") or 0)


async def bump_version(key: str) -> None:
    """Invalidate every entry whose key includes this version number."""
    await get_redis().incr(f"{PREFIX}version:{key}")
