from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.core.middlewares.access_log import AccessLogMiddleware
from app.core.middlewares.body_size import BodySizeMiddleware
from app.core.middlewares.request_id import RequestIdMiddleware
from app.core.middlewares.security_headers import SecurityHeadersMiddleware


def register_middlewares(app: FastAPI) -> None:
    """Added from the inside out: the last one here sees the request first."""
    app.add_middleware(BodySizeMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Request-Id"],
        expose_headers=["X-Request-Id", "Retry-After"],
    )
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(AccessLogMiddleware)
    app.add_middleware(RequestIdMiddleware)
