"""Facts about the current request or job, for logs and the audit trail."""

from contextvars import ContextVar
from dataclasses import dataclass
from uuid import UUID


@dataclass
class RequestContext:
    request_id: str = "-"
    ip: str | None = None
    user_agent: str | None = None
    # Filled in by the auth dependency once the caller is known.
    actor_id: UUID | None = None


_context: ContextVar[RequestContext | None] = ContextVar(
    "request_context", default=None
)


def get_context() -> RequestContext:
    context = _context.get()
    if context is None:
        context = RequestContext()
        _context.set(context)
    return context


def set_context(context: RequestContext) -> None:
    _context.set(context)
