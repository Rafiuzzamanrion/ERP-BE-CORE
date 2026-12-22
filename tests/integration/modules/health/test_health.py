import pytest

from app.core.config import settings
from app.core.queue import HEARTBEAT_KEY
from app.core.redis import get_redis


async def test_live(client):
    response = await client.get("/health/live")
    assert response.json() == {"status": "ok", "checks": {}}


async def test_ready(client):
    response = await client.get("/health/ready")
    assert response.status_code == 200
    assert response.json()["checks"] == {
        "database": "ok",
        "redis": "ok",
        "rabbitmq": "ok",
    }


async def test_not_ready_without_rabbitmq(client, monkeypatch):
    monkeypatch.setattr(settings, "RABBITMQ_URL", "amqp://erp:erp@localhost:1/")
    response = await client.get("/health/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "error"
    assert body["checks"]["rabbitmq"] == "error"
    assert body["checks"]["database"] == "ok"


async def test_not_ready_if_rabbitmq_does_not_answer(client, monkeypatch):
    async def silent(*_args):
        return False

    monkeypatch.setattr(
        "app.modules.health.services.health_service.RabbitBroker.ping", silent
    )
    response = await client.get("/health/ready")
    assert response.json()["checks"]["rabbitmq"] == "error"


async def test_worker_follows_the_heartbeat(client, monkeypatch):
    assert (await client.get("/health/worker")).status_code == 503
    await get_redis().set(HEARTBEAT_KEY, "alive", ex=5)
    assert (await client.get("/health/worker")).status_code == 200

    async def broken():
        raise ConnectionError

    monkeypatch.setattr(
        "app.modules.health.services.health_service.worker_is_alive", broken
    )
    assert (await client.get("/health/worker")).status_code == 503


@pytest.mark.parametrize("path", ["live", "ready", "worker"])
async def test_health_needs_no_sign_in(client, path):
    assert (await client.get(f"/health/{path}")).status_code in (200, 503)
