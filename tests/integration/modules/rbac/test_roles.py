from uuid import uuid4

import pytest

from app.core.redis import get_redis
from app.core.tenancy import set_tenant
from app.modules.rbac.constants import PERMISSIONS, PlatformRole
from app.modules.rbac.services.rbac_service import RbacService
from tests.factories import create_member, create_staff, create_tenant

ROLE = {"name": "Reception", "permissions": {"users.user.read": "all"}}


@pytest.fixture
async def owner():
    return await create_member(await create_tenant())


async def call(client, member, method: str, path: str = "", **body):
    return await client.request(
        method, f"/api/v1/roles{path}", json=body or None, headers=member.headers
    )


async def test_every_tenant_has_the_system_roles(client, owner):
    roles = (await call(client, owner, "GET")).json()["data"]
    assert {role["code"] for role in roles} == {
        "tenant_owner",
        "tenant_admin",
        "hr_manager",
        "hr_officer",
        "payroll_officer",
        "employee",
    }
    assert all(role["is_system"] for role in roles)
    two_factor = {role["code"] for role in roles if role["requires_two_factor"]}
    assert two_factor == {"tenant_owner", "tenant_admin"}


async def test_system_roles_are_read_only(client, owner):
    role = (await call(client, owner, "GET")).json()["data"][0]
    for method, body in (("PATCH", {"name": "x"}), ("DELETE", {})):
        response = await call(client, owner, method, f"/{role['id']}", **body)
        assert response.json()["code"] == "SYSTEM_ROLE_READ_ONLY"


async def test_custom_roles(client, owner):
    response = await call(client, owner, "POST", **ROLE)
    assert response.status_code == 201
    role = response.json()["data"]
    assert role["code"] == "custom-reception"
    path = f"/{role['id']}"

    change = {
        "name": "Front desk",
        "permissions": {"users.user.read": "own", "audit.log.read": "all"},
    }
    response = await call(client, owner, "PATCH", path, **change)
    updated = (await call(client, owner, "GET", path)).json()["data"]
    assert updated == response.json()["data"]
    assert updated["permissions"] == change["permissions"]

    # A new role may take the old name, but not the same code.
    second = (await call(client, owner, "POST", **ROLE)).json()["data"]
    assert second["code"] not in ("custom-reception", role["id"])
    response = await call(client, owner, "PATCH", path, name="RECEPTION")
    assert response.json()["code"] == "ROLE_NAME_TAKEN"

    assert (await call(client, owner, "DELETE", path)).is_success
    assert (await call(client, owner, "GET", path)).json()["code"] == "ROLE_NOT_FOUND"


async def test_a_bangla_name_gets_a_code_too(client, owner):
    response = await call(client, owner, "POST", **(ROLE | {"name": "অভ্যর্থনা"}))
    assert response.json()["data"]["code"].startswith("custom-")


async def test_a_role_in_use_cannot_be_deleted(client, owner):
    role = (await call(client, owner, "POST", **ROLE)).json()["data"]
    employee = await create_member(owner.tenant_id, "employee")
    await client.put(
        f"/api/v1/users/{employee.membership_id}/roles",
        json={"role_ids": [role["id"]]},
        headers=owner.headers,
    )
    response = await call(client, owner, "DELETE", f"/{role['id']}")
    assert response.json()["code"] == "ROLE_IN_USE"
    # Editing the role changes what its members may do at once.
    await call(client, owner, "PATCH", f"/{role['id']}", permissions={})
    response = await client.get("/api/v1/users", headers=employee.headers)
    assert response.json()["code"] == "FORBIDDEN"


@pytest.mark.parametrize(
    "permissions",
    [{"no.such.thing": "all"}, {"audit.log.read": "own"}, {"users.user.read": "x"}],
)
async def test_unknown_permissions_and_scopes_are_refused(client, owner, permissions):
    response = await call(client, owner, "POST", name="X", permissions=permissions)
    assert response.json()["code"] == "VALIDATION_ERROR"


async def test_nobody_can_make_a_role_stronger_than_themselves(client, owner):
    weak = {
        "name": "Clerk",
        "permissions": {"rbac.role.read": "all", "rbac.role.manage": "all"},
    }
    assert (await call(client, owner, "POST", **weak)).is_success
    clerk = await create_member(owner.tenant_id, "custom-clerk")
    strong = {"name": "Boss", "permissions": {"audit.log.read": "all"}}
    response = await call(client, clerk, "POST", **strong)
    assert response.json()["code"] == "GRANT_EXCEEDS_OWN"
    role = (await call(client, owner, "POST", **strong)).json()["data"]
    response = await call(client, clerk, "PATCH", f"/{role['id']}", name="x")
    assert response.json()["code"] == "GRANT_EXCEEDS_OWN"


async def test_roles_of_another_tenant_do_not_exist(client, owner):
    stranger = await create_member(await create_tenant("Other"))
    role = (await call(client, stranger, "POST", **ROLE)).json()["data"]
    for method in ("GET", "DELETE"):
        response = await call(client, owner, method, f"/{role['id']}")
        assert response.json()["code"] == "ROLE_NOT_FOUND"


async def test_the_permission_list_comes_from_the_code(client, owner):
    response = await client.get("/api/v1/permissions", headers=owner.headers)
    listed = {item["code"]: item["module"] for item in response.json()["data"]}
    assert listed.keys() == PERMISSIONS.keys()
    assert listed["users.user.read"] == "users"


async def test_access_is_cached_until_a_role_changes(session, owner):
    await set_tenant(session, owner.tenant_id)
    rbac = RbacService(session)
    first = await rbac.get_access(owner.membership_id)
    keys = await get_redis().keys(f"*access:{owner.tenant_id}:{owner.membership_id}*")
    assert len(keys) == 1
    assert await rbac.get_access(owner.membership_id) == first
    await rbac.ensure_system_roles(None)
    assert (await rbac.get_access(owner.membership_id)).roles_version > (
        first.roles_version
    )


async def test_platform_roles(session):
    rbac = RbacService(session)
    staff = await create_staff(PlatformRole.SUPPORT)
    assert await rbac.get_platform_role(staff.user_id) is PlatformRole.SUPPORT
    await rbac.set_platform_role(staff.user_id, PlatformRole.BILLING)
    assert await rbac.get_platform_role(staff.user_id) is PlatformRole.BILLING
    assert await rbac.get_platform_role(uuid4()) is None
