from datetime import timedelta

import pytest
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.exception_handlers import register_exception_handlers
from app.core.timezone import utcnow
from app.modules.auth.dependencies.auth_dependency import require_module
from app.modules.tenants.services.tenant_service import TenantService
from tests.factories import create_member, create_tenant


@pytest.fixture
async def ask():
    """Call a route that needs CRM. No real module exists yet to test with."""
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/crm", dependencies=[Depends(require_module("crm"))])
    async def crm():
        return {"code": "OK"}

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:

        async def call(member) -> str:
            return (await client.get("/crm", headers=member.headers)).json()["code"]

        yield call


async def test_require_module(ask, session, monkeypatch):
    tenant, other = await create_tenant(), await create_tenant("Other")
    member, stranger = await create_member(tenant), await create_member(other)
    tenants = TenantService(session)
    assert await ask(member) == "MODULE_NOT_ENABLED"

    await tenants.grant_module(tenant, "crm", utcnow() + timedelta(days=1))
    assert await ask(member) == "OK"
    assert await ask(stranger) == "MODULE_NOT_ENABLED"

    with monkeypatch.context() as patch:
        patch.setattr(
            "app.modules.tenants.repositories.tenant_repository.utcnow",
            lambda: utcnow() + timedelta(days=2),
        )
        assert await ask(member) == "MODULE_NOT_ENABLED"

    await tenants.revoke_module(tenant, "crm")
    assert await ask(member) == "MODULE_NOT_ENABLED"
    await tenants.grant_module(tenant, "crm", None)
    assert await ask(member) == "OK"


async def test_members_see_their_company(client):
    owner = await create_member(await create_tenant("Acme"))
    response = await client.get("/api/v1/tenants/current", headers=owner.headers)
    assert response.json()["data"]["name"] == "Acme"
