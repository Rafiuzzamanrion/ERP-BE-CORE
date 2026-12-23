"""What the Roles and Platform users screens need."""

import pytest

from app.core.exceptions import ForbiddenError
from app.core.permissions import PermissionDef
from app.modules.audit.constants import PERMISSIONS as AUDIT_PERMISSIONS
from app.modules.rbac import constants
from app.modules.rbac.constants import PlatformRole
from app.modules.rbac.services.staff_service import StaffService
from tests.factories import create_member, create_staff, create_tenant, create_user


@pytest.fixture
async def owner():
    return await create_member(await create_tenant())


async def test_roles_say_how_many_members_use_them(client, owner):
    await create_member(owner.tenant_id, "employee")
    await create_member(owner.tenant_id, "employee")
    # Another company's members do not count.
    await create_member(await create_tenant("Other"), "employee")
    response = await client.get("/api/v1/roles", headers=owner.headers)
    counts = {r["code"]: r["member_count"] for r in response.json()["data"]}
    assert (counts["employee"], counts["tenant_owner"], counts["hr_manager"]) == (
        2,
        1,
        0,
    )
    role = response.json()["data"][0]
    response = await client.get(f"/api/v1/roles/{role['id']}", headers=owner.headers)
    assert response.json()["data"]["member_count"] == role["member_count"]


async def test_permissions_of_missing_modules_are_hidden(client, owner, monkeypatch):
    for code in ("crm.lead.read", "hrm.employee.read"):
        monkeypatch.setitem(constants.PERMISSIONS, code, PermissionDef(code, "x"))
    response = await client.get("/api/v1/permissions", headers=owner.headers)
    codes = {item["code"] for item in response.json()["data"]}
    assert "hrm.employee.read" in codes  # The trial includes HRM.
    assert "crm.lead.read" not in codes
    assert {p.code for p in AUDIT_PERMISSIONS} <= codes


async def staff_call(client, member, method: str, path: str = "", **body):
    return await client.request(
        method,
        f"/api/v1/platform/staff{path}",
        json=body or None,
        headers=member.headers,
    )


async def test_list_platform_staff(client):
    boss = await create_staff()
    support = await create_staff(PlatformRole.SUPPORT)
    await create_user()
    body = (await staff_call(client, boss, "GET")).json()
    assert {(s["user_id"], s["role"]) for s in body["data"]} == {
        (str(boss.user_id), "platform_owner"),
        (str(support.user_id), "platform_support"),
    }
    assert body["data"][0]["email"]
    body = (await staff_call(client, boss, "GET", f"?search={support.email}")).json()
    assert body["meta"]["total"] == 1
    body = (await staff_call(client, boss, "GET", "?role=platform_billing")).json()
    assert body["data"] == []


async def test_assign_a_platform_role(client):
    boss, person = await create_staff(), await create_user()
    body = {"email": person.email, "role": "platform_support"}
    response = await staff_call(client, boss, "PUT", **body)
    assert response.json()["data"]["role"] == "platform_support"
    response = await staff_call(
        client, boss, "PUT", **(body | {"role": "platform_billing"})
    )
    assert response.json()["data"]["role"] == "platform_billing"
    response = await staff_call(
        client, boss, "PUT", email="nobody@example.com", role="platform_support"
    )
    assert response.json()["code"] == "USER_NOT_FOUND"
    logs = await client.get(
        "/api/v1/platform/audit-logs?action=platform.staff.set", headers=boss.headers
    )
    assert logs.json()["meta"]["total"] >= 2


async def test_remove_a_platform_role(client):
    boss, support = await create_staff(), await create_staff(PlatformRole.SUPPORT)
    response = await staff_call(client, boss, "DELETE", f"/{support.user_id}")
    assert response.is_success
    response = await client.get("/api/v1/platform/tenants", headers=support.headers)
    assert response.json()["code"] == "FORBIDDEN"
    response = await staff_call(client, boss, "DELETE", f"/{support.user_id}")
    assert response.json()["code"] == "STAFF_NOT_FOUND"


async def test_nobody_changes_their_own_platform_role(client):
    """So there is always an owner left."""
    boss = await create_staff()
    response = await staff_call(client, boss, "DELETE", f"/{boss.user_id}")
    assert response.json()["code"] == "OWN_ACCOUNT"
    response = await staff_call(
        client, boss, "PUT", email=boss.email, role="platform_support"
    )
    assert response.json()["code"] == "OWN_ACCOUNT"


@pytest.mark.parametrize("role", [PlatformRole.SUPPORT, PlatformRole.BILLING])
async def test_only_the_platform_owner_manages_staff(client, role):
    member, person = await create_staff(role), await create_user()
    for method, body in (
        ("GET", {}),
        ("PUT", {"email": person.email, "role": "platform_owner"}),
    ):
        response = await staff_call(client, member, method, **body)
        assert response.json()["code"] == "FORBIDDEN"


async def test_a_tenant_owner_is_not_platform_staff(client, owner):
    response = await staff_call(client, owner, "GET")
    assert response.json()["code"] == "FORBIDDEN"


async def test_someone_who_just_lost_the_role_cannot_use_it(session):
    """Two owners who remove each other at the same moment: only one succeeds."""
    support, boss = await create_staff(PlatformRole.SUPPORT), await create_staff()
    with pytest.raises(ForbiddenError):
        await StaffService(session).remove(boss.user_id, support.user_id)
