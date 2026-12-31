import pytest

from app.core.config import Environment, settings
from app.core.middlewares.body_size import BodySizeMiddleware
from app.core.middlewares.request_id import RequestIdMiddleware
from app.main import app, create_app


async def test_security_headers(client, monkeypatch):
    headers = (await client.get("/health/live")).headers
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Content-Security-Policy"].startswith("default-src 'none'")
    assert "Strict-Transport-Security" not in headers
    docs = await client.get("/api-docs")
    assert docs.status_code == 200
    assert "Content-Security-Policy" not in docs.headers
    monkeypatch.setattr(settings, "ENVIRONMENT", Environment.PRODUCTION)
    headers = (await client.get("/health/live")).headers
    assert headers["Strict-Transport-Security"]


def test_no_docs_in_production(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", Environment.PRODUCTION)
    assert create_app().openapi_url is None


async def test_request_ids(client):
    response = await client.get("/nowhere", headers={"X-Request-Id": "good-id-123"})
    assert response.headers["X-Request-Id"] == "good-id-123"
    assert response.json() == {
        "success": False,
        "message": "Not Found",
        "code": "NOT_FOUND",
        "request_id": "good-id-123",
    }
    response = await client.get("/nowhere", headers={"X-Request-Id": "bad id\\n"})
    assert response.json()["request_id"] != "bad id\\n"


async def test_cors_allows_only_the_web_app(client):
    for origin, allowed in (("http://localhost:3010", True), ("http://evil", False)):
        response = await client.get("/health/live", headers={"Origin": origin})
        assert ("access-control-allow-origin" in response.headers) is allowed


async def test_large_bodies_are_refused(client, monkeypatch):
    monkeypatch.setattr(settings, "MAX_BODY_BYTES", 10)
    path = "/api/v1/auth/refresh"
    response = await client.post(path, content=b"x" * 11)
    assert response.json()["code"] == "BODY_TOO_LARGE"

    async def chunks():
        for _ in range(3):
            yield b"xxxxx"

    # Without a Content-Length, the limit applies while reading.
    response = await client.post(path, content=chunks())
    assert response.status_code == 413


async def test_unexpected_errors_tell_nothing(client, monkeypatch):
    async def broken(*_args):
        raise RuntimeError("the secret reason")

    monkeypatch.setattr(
        "app.modules.auth.services.session_service.SessionService.refresh", broken
    )
    response = await client.post("/api/v1/auth/refresh", json={"refresh_token": "x"})
    assert response.status_code == 500
    assert response.json()["code"] == "INTERNAL_ERROR"
    assert "secret" not in response.text


async def test_a_lost_race_is_a_conflict(client, monkeypatch):
    """Two requests pass the same check, then the database refuses the second."""
    from tests.factories import create_member, create_tenant, create_user

    owner = await create_member(await create_tenant())
    user = await create_user()

    async def see_nobody(*_args):
        return None

    monkeypatch.setattr(
        "app.modules.users.services.user_service.UserRepository.get_by_email",
        see_nobody,
    )
    response = await client.post(
        "/api/v1/users/invite",
        json={"email": user.email, "name": "X"},
        headers=owner.headers,
    )
    assert response.status_code == 409
    assert response.json()["code"] == "CONFLICT"


@pytest.mark.parametrize("middleware", [BodySizeMiddleware, RequestIdMiddleware])
async def test_middlewares_leave_other_traffic_alone(middleware):
    seen = []

    async def inner(scope, _receive, _send):
        seen.append(scope["type"])

    await middleware(inner)({"type": "lifespan"}, None, None)
    assert seen == ["lifespan"]


async def test_lifespan(monkeypatch):
    calls = []

    async def close():
        calls.append("closed")

    monkeypatch.setattr("app.core.lifespan.init_database", lambda: calls.append("open"))
    monkeypatch.setattr("app.core.lifespan.close_connections", close)
    async with app.router.lifespan_context(app):
        assert calls == ["open"]
    assert calls == ["open", "closed"]


def test_every_route_is_listed_under_its_module():
    tags = {
        tag
        for path in app.openapi()["paths"].values()
        for operation in path.values()
        for tag in operation.get("tags", ["(none)"])
    }
    assert tags == {
        "Approvals",
        "Audit",
        "Auth",
        "HRM",
        "Health",
        "Notifications",
        "Platform",
        "Roles",
        "Tenants",
        "Users",
    }
