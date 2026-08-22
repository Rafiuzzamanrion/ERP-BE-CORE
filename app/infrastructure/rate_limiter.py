import redis
from slowapi import Limiter

from app.core.config import settings
from app.core.security import verify_token
from app.infrastructure.logging import create_logger

logger = create_logger(__name__)


def _rate_limit_key(request):
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        try:
            payload = verify_token(auth[7:])
            user_id = payload.get("id")
            if user_id:
                return f"user:{user_id}"
        except Exception:
            pass
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return f"ip:{forwarded.split(',')[0].strip()}"
    return f"ip:{request.client.host if request.client else 'unknown'}"


def _resolve_storage_uri() -> str:
    uri = (settings.REDIS_URL or "").strip()
    if not uri or uri.lower() in ("memory://", "memory", "none"):
        return "memory://"

    if uri.startswith(("redis://", "rediss://")):
        try:
            client = redis.from_url(uri, socket_connect_timeout=2, socket_timeout=2)
            client.ping()
            logger.info("redis_connected", host=uri.split("@")[-1])
            return uri
        except Exception as e:
            logger.warning(
                "redis_connection_failed_falling_back_to_memory",
                error=str(e),
            )
            return "memory://"

    return "memory://"


limiter = Limiter(
    key_func=_rate_limit_key,
    storage_uri=_resolve_storage_uri(),
    storage_options={"socket_connect_timeout": 2, "socket_timeout": 2},
    strategy="moving-window",
)


def rate_limit(max_requests: int, window_seconds: int):
    """Rate limit decorator.
    Usage: @rate_limit(20, 900)
    """
    return limiter.limit(f"{max_requests}/{window_seconds}seconds")

