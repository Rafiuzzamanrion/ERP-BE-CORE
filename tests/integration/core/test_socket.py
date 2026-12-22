import asyncio
from datetime import timedelta

import pytest
from socketio.exceptions import ConnectionRefusedError as SocketRefused

from app.core import socket
from app.core.timezone import utcnow
from app.main import authenticate_socket
from tests.factories import create_member, create_staff, create_tenant


@pytest.fixture
def server(monkeypatch):
    """Record what the Socket.IO server is told to do."""
    calls = []

    def record(name):
        async def call(*args, **kwargs):
            calls.append((name, *args, *kwargs.values()))

        return call

    for name in ("enter_room", "disconnect", "emit"):
        monkeypatch.setattr(socket.sio, name, record(name))
    monkeypatch.setattr(
        socket.sio, "start_background_task", lambda *args: calls.append(args)
    )
    return calls


async def connect(auth):
    await socket.sio.handlers["/"]["connect"]("sid", {}, auth)


async def test_members_join_their_own_rooms(server):
    owner = await create_member(await create_tenant())
    await connect({"token": owner.access_token})
    assert server[0] == ("enter_room", "sid", f"user:{owner.user_id}")
    assert server[1] == ("enter_room", "sid", f"tenant:{owner.tenant_id}")
    assert server[2][0] is socket._disconnect_at


async def test_staff_have_no_tenant_room(server):
    staff = await create_staff()
    identity = await authenticate_socket(staff.access_token)
    assert identity.tenant_id is None
    await connect({"token": staff.access_token})
    assert [call[0] for call in server[:-1]] == ["enter_room"]


@pytest.mark.parametrize("auth", [None, "text", {}, {"token": "bad"}])
async def test_strangers_are_refused(server, auth):
    with pytest.raises(SocketRefused):
        await connect(auth)
    assert server == []


async def test_suspended_tenants_are_refused(server, session):
    from app.modules.tenants.services.tenant_service import TenantService

    owner = await create_member(await create_tenant())
    await TenantService(session).suspend(owner.tenant_id, "Not paid")
    with pytest.raises(SocketRefused) as refused:
        await connect({"token": owner.access_token})
    assert refused.value.error_args == {"message": "TENANT_SUSPENDED"}


async def test_a_socket_ends_with_its_token(server):
    task = asyncio.create_task(
        socket._disconnect_at("sid", utcnow() + timedelta(milliseconds=50))
    )
    await asyncio.sleep(0)
    assert server == []
    await task
    assert server == [("disconnect", "sid")]


async def test_emit_goes_to_one_room(server):
    owner = await create_member(await create_tenant())
    await socket.emit_to_user(owner.user_id, "event", {})
    await socket.emit_to_tenant(owner.tenant_id, "event", {})
    assert [call[-1] for call in server] == [
        f"user:{owner.user_id}",
        f"tenant:{owner.tenant_id}",
    ]
