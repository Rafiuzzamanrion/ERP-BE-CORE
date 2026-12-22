from typing import Any

import sentry_sdk

from app.core.config import settings

SENSITIVE_HEADERS = ("authorization", "cookie", "token", "secret", "key")


def scrub(event: dict[str, Any], _hint: dict | None = None) -> dict[str, Any]:
    """Send no request bodies, cookies, query strings or user details to Sentry."""
    request = event.get("request", {})
    for key in ("data", "cookies", "query_string", "env"):
        request.pop(key, None)
    request["headers"] = {
        name: value
        for name, value in request.get("headers", {}).items()
        if not any(part in name.lower() for part in SENSITIVE_HEADERS)
    }
    event["request"] = request
    event.pop("user", None)
    return event


def init_sentry() -> None:
    if settings.SENTRY_DSN:
        sentry_sdk.init(
            dsn=settings.SENTRY_DSN,
            environment=settings.ENVIRONMENT,
            send_default_pii=False,
            include_local_variables=False,
            before_send=scrub,
        )
