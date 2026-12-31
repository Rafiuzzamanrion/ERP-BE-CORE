"""What the Users screen needs on top of the basics in test_users.py."""

import pytest

from app.modules.rbac.constants import OWNER_ROLE
from tests.factories import create_member, create_tenant

INVITE = {"email": "new@example.com", "name": "New"}


@pytest.fixture
async def owner():
    return await create_member(await create_tenant())


async def call(client, member, method: str, path: str = "", **body):
    return await client.request(
        method, f"/api/v1/users{path}", json=body or None, headers=member.headers
    )


async def role_id(client, member, code: str) -> str:
    response = await client.get("/api/v1/roles", headers=member.headers)
    return next(r["id"] for r in response.json()["data"] if r["code"] == code)


async def test_list_filters_by_role(client, owner):
    employee = await create_member(owner.tenant_id, "employee")
    role = await role_id(client, owner, "employee")
    body = (await call(client, owner, "GET", f"?role_id={role}")).json()
    assert [m["id"] for m in body["data"]] == [str(employee.membership_id)]
    assert body["meta"]["total"] == 1


async def test_a_role_of_another_tenant_finds_nobody(client, owner):
    stranger = await create_member(await create_tenant("Other"))
    role = await role_id(client, stranger, OWNER_ROLE)
    body = (await call(client, owner, "GET", f"?role_id={role}")).json()
    assert body["data"] == []


async def test_list_sorts(client, owner):
    for name in ("Abul", "Zahid"):
        body = {"email": f"{name.lower()}@example.com", "name": name}
        await call(client, owner, "POST", "/invite", **body)

    async def names(sort: str) -> list[str]:
        response = await call(client, owner, "GET", f"?sort={sort}")
        return [m["name"] for m in response.json()["data"]]

    assert await names("name") == ["Abul", "Test User", "Zahid"]
    assert await names("-name") == ["Zahid", "Test User", "Abul"]
    assert (await names("email"))[0] == "Abul"
    response = await call(client, owner, "GET", "?sort=password_hash")
    assert response.json()["code"] == "VALIDATION_ERROR"


async def test_the_owner_is_protected(client, owner):
    admin = await create_member(owner.tenant_id, "tenant_admin")
    second = await create_member(owner.tenant_id)
    path = f"/{owner.membership_id}"
    for actor in (admin, second):
        response = await call(client, actor, "POST", f"{path}/deactivate")
        assert response.json()["code"] == "OWNER_PROTECTED"
    for actor in (owner, second):
        response = await call(client, actor, "PUT", f"{path}/roles", role_ids=[])
        assert response.json()["code"] == "OWNER_PROTECTED"


async def test_an_owner_can_get_another_role_as_well(client, owner):
    roles = [
        await role_id(client, owner, OWNER_ROLE),
        await role_id(client, owner, "employee"),
    ]
    path = f"/{owner.membership_id}/roles"
    response = await call(client, owner, "PUT", path, role_ids=roles)
    assert len(response.json()["data"]["roles"]) == 2


async def test_cancel_an_invitation(client, owner):
    member = (await call(client, owner, "POST", "/invite", **INVITE)).json()["data"]
    path = f"/{member['id']}"
    response = await call(client, owner, "POST", f"{path}/cancel-invite")
    assert response.json()["data"]["status"] == "deactivated"
    response = await call(client, owner, "POST", f"{path}/cancel-invite")
    assert response.json()["code"] == "MEMBERSHIP_STATUS"
    logs = await client.get(
        "/api/v1/audit-logs?action=users.invite.cancel", headers=owner.headers
    )
    assert logs.json()["meta"]["total"] == 1


async def test_only_invitations_can_be_cancelled(client, owner):
    employee = await create_member(owner.tenant_id, "employee")
    path = f"/{employee.membership_id}/cancel-invite"
    response = await call(client, owner, "POST", path)
    assert response.json()["code"] == "MEMBERSHIP_STATUS"
    assert (await call(client, employee, "POST", path)).json()["code"] == "FORBIDDEN"


async def test_reactivating_an_invitation_sends_it_again(client, owner, session):
    from sqlalchemy import text

    member = (await call(client, owner, "POST", "/invite", **INVITE)).json()["data"]
    await call(client, owner, "POST", f"/{member['id']}/cancel-invite")
    response = await call(client, owner, "POST", f"/{member['id']}/reactivate")
    assert response.json()["data"]["status"] == "invited"
    count = "SELECT count(*) FROM outbox_events WHERE type = 'user.invited'"
    assert await session.scalar(text(count)) == 2


async def test_employees_do_not_see_users(client, owner):
    employee = await create_member(owner.tenant_id, "employee")
    assert (await call(client, employee, "GET")).json()["code"] == "FORBIDDEN"
    me = await client.get("/api/v1/auth/me", headers=employee.headers)
    assert me.json()["data"]["permissions"] == dict.fromkeys(
        (
            "approvals.delegation.manage",
            "approvals.request.read",
            "approvals.task.decide",
            "hrm.document.read",
            "hrm.employee.read",
            "hrm.lifecycle.read",
        ),
        "own",
    )
