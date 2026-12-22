from collections.abc import Awaitable, Callable

from fastapi import Request

from app.core.exceptions import RateLimitedError
from app.core.redis import get_redis

PREFIX = "erp:rate:"

# One script, so a crash between the two commands cannot leave a key without an expiry.
_HIT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return {count, redis.call('TTL', KEYS[1])}
"""


async def hit(key: str, limit: int, window_seconds: int) -> None:
    """Count one attempt, and raise once there were more than `limit` in the window."""
    count, ttl = await get_redis().eval(_HIT, 1, PREFIX + key, window_seconds)
    if count > limit:
        raise RateLimitedError(headers={"Retry-After": str(ttl)})


def rate_limit(
    name: str, limit: int, window_seconds: int
) -> Callable[[Request], Awaitable[None]]:
    """Dependency that limits a route per client IP.

    The IP is the peer address. Behind a proxy, run uvicorn with --proxy-headers and
    --forwarded-allow-ips, so that clients cannot choose their own address.
    """

    async def dependency(request: Request) -> None:
        ip = request.client.host if request.client else "unknown"
        await hit(f"{name}:{ip}", limit, window_seconds)

    return dependency
