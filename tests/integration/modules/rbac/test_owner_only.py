"""`tenants.tenant.manage` belongs to the Owner role only (ADR-020)."""

import pytest

from app.core.permissions import Scope
from app.core.tenancy import set_tenant
from app.modules.rbac.constants import OWNER_ROLE, PERMISSIONS, ROLE_TEMPLATES
from app.modules.rbac.models.role_model import Role, RolePermission
from app.modules.tenants.constants import TENANT_MANAGE
from app.ops import check_owner_permission
from tests.factories import create_member, create_tenant


@pytest.fixture
async def owner():
    return await create_member(await create_tenant())


async def call(client, member, method: str, path: str, **body):
    return await client.request(
        method, f"/api/v1{path}", json=body or None, headers=member.headers
    )


async def old_role(session, tenant_id, name: str = "Old boss") -> Role:
    """A custom role from before the rule."""
    await set_tenant(session, tenant_id)
    role = Role(
        tenant_id=tenant_id,
        code="custom-old-boss",
        name=name,
        grants=[
            RolePermission(
                tenant_id=tenant_id, permission_code=TENANT_MANAGE, scope=Scope.ALL
            )
        ],
    )
    session.add(role)
    await session.commit()
    return role


def test_only_the_owner_template_has_it():
    owner_only = {code for code, p in PERMISSIONS.items() if p.owner_only}
    assert owner_only == {TENANT_MANAGE}
    holders = {t.code for t in ROLE_TEMPLATES if owner_only & t.permissions.keys()}
    assert holders == {OWNER_ROLE}


async def test_a_custom_role_cannot_have_it(client, owner):
    grant = {"permissions": {TENANT_MANAGE: "all"}}
    admin = await create_member(owner.tenant_id, "tenant_admin")
    for member in (owner, admin):
        response = await call(client, member, "POST", "/roles", name="Boss", **grant)
        assert response.status_code == 403
        assert response.json()["code"] == "OWNER_ONLY_PERMISSION"
    role = await call(client, owner, "POST", "/roles", name="Clerk", permissions={})
    path = f"/roles/{role.json()['data']['id']}"
    response = await call(client, owner, "PATCH", path, **grant)
    assert response.json()["code"] == "OWNER_ONLY_PERMISSION"


async def test_no_assignment_or_invitation_gives_it(client, session, owner):
    employee = await create_member(owner.tenant_id, "employee")
    roles = (await call(client, owner, "GET", "/roles")).json()["data"]
    owner_role = next(r["id"] for r in roles if r["code"] == OWNER_ROLE)
    for role_id in (owner_role, str((await old_role(session, owner.tenant_id)).id)):
        path = f"/users/{employee.membership_id}/roles"
        response = await call(client, owner, "PUT", path, role_ids=[role_id])
        assert response.json()["code"] == "OWNER_ONLY_PERMISSION"
        invite = {"email": "new@example.com", "name": "New", "role_ids": [role_id]}
        response = await call(client, owner, "POST", "/users/invite", **invite)
        assert response.json()["code"] == "OWNER_ONLY_PERMISSION"
    # The owner keeps it when their other roles change.
    clerk = next(r["id"] for r in roles if r["code"] == "employee")
    path = f"/users/{owner.membership_id}/roles"
    response = await call(client, owner, "PUT", path, role_ids=[owner_role, clerk])
    assert response.is_success, response.text


async def test_an_old_role_can_be_repaired(client, session, owner):
    role = await old_role(session, owner.tenant_id)
    path = f"/roles/{role.id}"
    response = await call(client, owner, "PATCH", path, permissions={})
    assert response.json()["data"]["permissions"] == {}


async def test_the_permission_list_marks_it(client, owner):
    data = (await call(client, owner, "GET", "/permissions")).json()["data"]
    assert [p["code"] for p in data if p["owner_only"]] == [TENANT_MANAGE]


async def test_the_ops_check_reports_old_roles(session, owner):
    await create_tenant("Clean")
    assert await check_owner_permission.run(session) == []
    await old_role(session, owner.tenant_id)
    (line,) = await check_owner_permission.run(session)
    assert "Old boss" in line and str(owner.tenant_id) in line
