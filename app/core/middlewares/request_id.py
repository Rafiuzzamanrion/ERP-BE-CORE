import re
from uuid import uuid4

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.context import RequestContext, set_context

_VALID = re.compile(r"[A-Za-z0-9_-]{8,64}")


class RequestIdMiddleware:
    """Start the request context, and return its id so a user can quote it."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        # A client's own id ends up in the logs, so accept only harmless characters.
        given = headers.get("x-request-id", "")
        request_id = given if _VALID.fullmatch(given) else uuid4().hex
        set_context(
            RequestContext(
                request_id=request_id,
                ip=scope["client"][0] if scope.get("client") else None,
                user_agent=headers.get("user-agent", "")[:255] or None,
            )
        )

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["X-Request-Id"] = request_id
            await send(message)

        await self.app(scope, receive, send_with_id)
