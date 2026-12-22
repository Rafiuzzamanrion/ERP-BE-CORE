from datetime import timedelta

import pytest
from sqlalchemy import text

from app.core.timezone import utcnow
from app.modules.rbac.constants import PlatformRole
from tests.factories import create_member, create_staff, create_tenant

NEW = {
    "name": "Jamuna Group",
    "owner_name": "Salma",
    "owner_email": "salma@example.com",
}


@pytest.fixture
async def staff():
    return await create_staff()


async def call(client, member, method: str, path: str, **body):
    return await client.request(
        method,
        f"/api/v1/platform{path}",
        json=body if method in ("POST", "PUT") else None,
        headers=member.headers,
    )


async def test_create_a_tenant_invites_its_owner(client, staff, session):
    response = await call(client, staff, "POST", "/tenants", **NEW)
    assert response.status_code == 201, response.text
    tenant = response.json()["data"]
    assert (tenant["slug"], tenant["currency"]) == ("jamuna-group", "BDT")
    assert tenant["timezone"] == "Asia/Dhaka"
    events = await session.execute(text("SELECT type, tenant_id FROM outbox_events"))
    assert [(e.type, str(e.tenant_id)) for e in events] == [
        ("user.invited", tenant["id"])
    ]
    response = await call(client, staff, "GET", f"/tenants/{tenant['id']}")
    detail = response.json()["data"]
    assert detail["subscription"]["status"] == "trialing"
    assert [m["module_code"] for m in detail["modules"]] == ["hrm"]

    # The same name gets its own slug.
    response = await call(client, staff, "POST", "/tenants", **NEW)
    assert response.json()["data"]["slug"] == "jamuna-group-2"


async def test_create_a_tenant_on_a_plan(client, staff):
    response = await call(client, staff, "POST", "/tenants", **NEW, plan_code="nope")
    assert response.json()["code"] == "PLAN_NOT_FOUND"
    response = await call(
        client,
        staff,
        "POST",
        "/tenants",
        **(NEW | {"name": "যমুনা"}),
        plan_code="standard",
    )
    tenant = response.json()["data"]
    assert tenant["slug"] == "company"
    detail = await call(client, staff, "GET", f"/tenants/{tenant['id']}")
    assert detail.json()["data"]["subscription"]["status"] == "active"
    plans = (await call(client, staff, "GET", "/plans")).json()["data"]
    assert [plan["code"] for plan in plans] == ["trial", "standard"]


async def test_list_tenants(client, staff):
    await create_tenant("Alpha")
    await create_tenant("Beta")
    body = (await call(client, staff, "GET", "/tenants")).json()
    assert [tenant["name"] for tenant in body["data"]] == ["Beta", "Alpha"]
    body = (await call(client, staff, "GET", "/tenants?search=alp")).json()
    assert [tenant["name"] for tenant in body["data"]] == ["Alpha"]
    body = (await call(client, staff, "GET", "/tenants?status=suspended")).json()
    assert body["meta"]["total"] == 0


async def test_suspension_blocks_at_once_and_keeps_everything(client, staff):
    tenant = await create_tenant()
    owner = await create_member(tenant)
    path = f"/tenants/{tenant}"

    async def list_users():
        return await client.get("/api/v1/users", headers=owner.headers)

    before = (await list_users()).json()
    response = await call(client, staff, "POST", f"{path}/suspend", reason="Not paid")
    assert response.json()["data"]["suspension_reason"] == "Not paid"
    assert (await list_users()).json()["code"] == "TENANT_SUSPENDED"
    # They can still sign in and see why.
    me = (await client.get("/api/v1/auth/me", headers=owner.headers)).json()["data"]
    assert me["tenants"][0]["suspended"] is True
    assert me["permissions"] == {}
    response = await call(client, staff, "POST", f"{path}/suspend", reason="Again")
    assert response.json()["code"] == "TENANT_STATUS_UNCHANGED"

    response = await call(client, staff, "POST", f"{path}/resume")
    assert response.json()["data"]["suspended_at"] is None
    assert (await list_users()).json() == before


async def test_modules_are_granted_and_revoked(client, staff):
    tenant = await create_tenant()
    path = f"/tenants/{tenant}/modules"
    until = (utcnow() + timedelta(days=5)).isoformat()
    response = await call(client, staff, "PUT", f"{path}/crm", valid_until=until)
    assert response.json()["data"]["status"] == "active"
    response = await call(client, staff, "PUT", f"{path}/crm")
    assert response.json()["data"]["valid_until"] is None
    response = await call(client, staff, "DELETE", f"{path}/crm")
    assert response.json()["data"]["status"] == "revoked"

    past = (utcnow() - timedelta(days=1)).isoformat()
    for method, module, body, code in (
        ("PUT", "crm", {"valid_until": past}, "INVALID_END_DATE"),
        ("PUT", "rockets", {}, "UNKNOWN_MODULE"),
        ("DELETE", "rockets", {}, "UNKNOWN_MODULE"),
    ):
        response = await call(client, staff, method, f"{path}/{module}", **body)
        assert response.json()["code"] == code


async def test_unknown_tenants(client, staff):
    path = "/tenants/00000000-0000-0000-0000-000000000000"
    for method, route, body in (
        ("GET", "", {}),
        ("POST", "/resume", {}),
        ("PUT", "/modules/hrm", {}),
    ):
        response = await call(client, staff, method, path + route, **body)
        assert response.json()["code"] == "TENANT_NOT_FOUND"


async def test_platform_permissions(client):
    tenant = await create_tenant()
    owner = await create_member(tenant)
    support = await create_staff(PlatformRole.SUPPORT)
    billing = await create_staff(PlatformRole.BILLING)
    suspend = ("POST", f"/tenants/{tenant}/suspend", {"reason": "Test"})
    grant = ("PUT", f"/tenants/{tenant}/modules/crm", {})
    for member, request, allowed in (
        (owner, ("GET", "/tenants", {}), False),
        (support, ("GET", "/tenants", {}), True),
        (support, grant, False),
        (support, suspend, False),
        (billing, grant, True),
        (billing, suspend, False),
        (billing, ("GET", "/audit-logs", {}), False),
    ):
        method, path, body = request
        response = await call(client, member, method, path, **body)
        assert response.is_success is allowed, (member, request)
        assert allowed or response.json()["code"] == "FORBIDDEN"


async def test_platform_actions_are_logged(client, staff):
    tenant = await create_tenant()
    await call(client, staff, "POST", f"/tenants/{tenant}/suspend", reason="Not paid")
    logs = (await call(client, staff, "GET", "/audit-logs")).json()["data"]
    assert logs[0]["action"] == "platform.tenant.suspend"
    assert logs[0]["actor_id"] == str(staff.user_id)
    assert logs[0]["tenant_id"] == str(tenant)
    assert logs[0]["changes"]["status"] == {"before": "active", "after": "suspended"}
    assert logs[0]["ip"]
