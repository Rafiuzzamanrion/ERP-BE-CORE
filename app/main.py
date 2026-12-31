import socketio
from fastapi import FastAPI

from app.api.v1.router import router as api_router
from app.core.base_model import import_all_models
from app.core.config import Environment, settings
from app.core.database import session_factory
from app.core.exception_handlers import register_exception_handlers
from app.core.lifespan import lifespan
from app.core.logger import setup_logging
from app.core.middlewares import register_middlewares
from app.core.middlewares.security_headers import DOCS_PATH
from app.core.sentry import init_sentry
from app.core.socket import SocketIdentity, register_socket_handlers, sio
from app.modules.auth.services.access_service import AccessService
from app.modules.health.routes.health_route import router as health_router
from app.startup import register_modules


async def authenticate_socket(token: str) -> SocketIdentity:
    """The same checks as for a request, so a suspended tenant gets no socket."""
    async with session_factory() as session:
        service = AccessService(session)
        principal = await service.authenticate(token)
        if principal.claims.tenant_id:
            await service.enter_tenant(principal)
        return SocketIdentity(
            user_id=principal.user_id,
            tenant_id=principal.claims.tenant_id,
            expires_at=principal.claims.expires_at,
        )


def create_app() -> FastAPI:
    setup_logging()
    init_sentry()
    import_all_models()
    register_modules()
    show_docs = settings.ENVIRONMENT is not Environment.PRODUCTION
    app = FastAPI(
        title="ERP-SoftQare API",
        version="0.1.0",
        docs_url=DOCS_PATH if show_docs else None,
        redoc_url=None,
        openapi_url=f"{DOCS_PATH}.json" if show_docs else None,
        lifespan=lifespan,
    )
    register_middlewares(app)
    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(api_router)
    return app


app = create_app()
register_socket_handlers(authenticate_socket)
# What uvicorn serves: Socket.IO on /socket.io, and the API on everything else.
socket_app = socketio.ASGIApp(sio, app)
