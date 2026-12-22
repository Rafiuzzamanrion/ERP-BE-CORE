"""Realtime. Clients connect with their access token and only ever receive."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import socketio

# Not Python's built-in of the same name: only this one sends its message on.
from socketio.exceptions import ConnectionRefusedError as SocketRefused

from app.core.config import settings
from app.core.exceptions import AppException
from app.core.logger import create_logger
from app.core.timezone import utcnow

logger = create_logger("socketio")

sio = socketio.AsyncServer(
    async_mode="asgi",
    cors_allowed_origins=settings.cors_origins,
    client_manager=socketio.AsyncRedisManager(settings.REDIS_URL, channel="erp:socket"),
)


@dataclass(frozen=True)
class SocketIdentity:
    user_id: UUID
    tenant_id: UUID | None
    expires_at: datetime


type Authenticate = Callable[[str], Awaitable[SocketIdentity]]


def tenant_room(tenant_id: UUID) -> str:
    return f"tenant:{tenant_id}"


def user_room(user_id: UUID) -> str:
    return f"user:{user_id}"


def register_socket_handlers(authenticate: Authenticate) -> None:
    async def connect(sid: str, _environ: dict, auth: dict | None) -> None:
        token = auth.get("token") if isinstance(auth, dict) else None
        if not token:
            raise SocketRefused("UNAUTHORIZED")
        try:
            identity = await authenticate(token)
        except AppException as exc:
            raise SocketRefused(exc.code) from exc
        await sio.enter_room(sid, user_room(identity.user_id))
        if identity.tenant_id:
            await sio.enter_room(sid, tenant_room(identity.tenant_id))
        # A socket must not outlive its token. The client reconnects with a new one.
        sio.start_background_task(_disconnect_at, sid, identity.expires_at)

    sio.on("connect", connect)


async def _disconnect_at(sid: str, moment: datetime) -> None:
    await asyncio.sleep(max(0, (moment - utcnow()).total_seconds()))
    await sio.disconnect(sid)


async def emit_to_user(user_id: UUID, event: str, data: dict) -> None:
    await sio.emit(event, data, room=user_room(user_id))


async def emit_to_tenant(tenant_id: UUID, event: str, data: dict) -> None:
    await sio.emit(event, data, room=tenant_room(tenant_id))
