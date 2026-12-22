from uuid import uuid4

import pytest

from app.core.tenancy import set_tenant
from app.modules.rbac.exceptions import RoleNotFoundError
from app.modules.users.exceptions import MembershipStatusError, UserNotFoundError
from app.modules.users.services.membership_service import MembershipService
from app.modules.users.services.user_service import UserService
from tests.factories import create_member, create_tenant, create_user

INVITE = {"email": "new@example.com", "name": "New"}


@pytest.fixture
async def owner():
    return await create_member(await create_tenant())


@pytest.fixture
async def employee(owner):
    return await create_member(owner.tenant_id, "employee")


async def roles_by_code(client, member) -> dict[str, str]:
    response = await client.get("/api/v1/roles", headers=member.headers)
    return {role["code"]: role["id"] for role in response.json()["data"]}


async def call(client, member, method: str, path: str, **body):
    return await client.request(
        method, f"/api/v1/users{path}", json=body or None, headers=member.headers
    )


async def test_list_filters_and_pages(client, owner, employee):
    body = (await call(client, owner, "GET", "?limit=1")).json()
    assert body["meta"] == {"page": 1, "limit": 1, "total": 2, "total_pages": 2}
    assert len(body["data"]) == 1
    response = await call(client, owner, "GET", f"?search={employee.email[:8]}")
    assert employee.email in [member["email"] for member in response.json()["data"]]
    # "%" is a character to look for, not a wildcard.
    for query in ("?status=deactivated", "?search=%25"):
        assert (await call(client, owner, "GET", query)).json()["data"] == []


async def test_own_scope_shows_only_yourself(client, owner, employee):
    response = await call(client, employee, "GET", "")
    assert [m["id"] for m in response.json()["data"]] == [str(employee.membership_id)]
    response = await call(client, employee, "GET", f"/{employee.membership_id}")
    assert response.is_success
    path = f"/{owner.membership_id}"
    assert (await call(client, employee, "GET", path)).status_code == 404
    response = await call(client, employee, "PATCH", path, display_name="x")
    assert response.status_code == 404


async def test_users_of_another_tenant_do_not_exist(client, owner):
    stranger = await create_member(await create_tenant("Other"))
    for method, path, body in (
        ("GET", "", {}),
        ("PATCH", "", {"display_name": "x"}),
        ("POST", "/deactivate", {}),
        ("POST", "/reactivate", {}),
        ("PUT", "/roles", {"role_ids": []}),
    ):
        response = await call(
            client, owner, method, f"/{stranger.membership_id}{path}", **body
        )
        assert response.json()["code"] == "USER_NOT_FOUND", path


async def test_permissions_are_needed(client, owner, employee):
    path = f"/{owner.membership_id}"
    for method, route, body in (
        ("POST", "/invite", INVITE),
        ("POST", f"{path}/deactivate", {}),
        ("PUT", f"{path}/roles", {"role_ids": []}),
    ):
        response = await call(client, employee, method, route, **body)
        assert response.json()["code"] == "FORBIDDEN"


async def test_update_changes_the_name_in_this_tenant_only(client, owner, employee):
    path = f"/{employee.membership_id}"
    response = await call(client, owner, "PATCH", path, display_name="Karim (HR)")
    assert response.json()["data"]["name"] == "Karim (HR)"
    profile = await client.get("/api/v1/auth/me", headers=employee.headers)
    assert profile.json()["data"]["user"]["name"] == "Test User"


async def test_profile(client, owner, employee):
    async def patch(member, **body):
        return await call(client, member, "PATCH", "/me", **body)

    response = await patch(owner, phone="01712345678", timezone="Asia/Tokyo")
    assert response.json()["data"]["timezone"] == "Asia/Tokyo"
    # Saving your own number again is fine, taking someone else's is not.
    assert (await patch(owner, phone="+8801712345678", name="Boss")).is_success
    response = await patch(employee, phone="01712345678")
    assert response.json()["code"] == "PHONE_TAKEN"
    response = await patch(owner, timezone="Mars/Base")
    assert response.json()["errors"] == [
        {"field": "timezone", "message": "Unknown time zone"}
    ]
    data = (await patch(owner, phone=None, name=None)).json()["data"]
    assert (data["phone"], data["name"]) == (None, "Boss")


async def test_invite_with_roles_once(client, owner):
    roles = await roles_by_code(client, owner)
    body = INVITE | {"role_ids": [roles["hr_officer"]]}
    response = await call(client, owner, "POST", "/invite", **body)
    assert [r["code"] for r in response.json()["data"]["roles"]] == ["hr_officer"]
    response = await call(client, owner, "POST", "/invite", **body)
    assert response.json()["code"] == "ALREADY_MEMBER"


async def test_resend_invite(client, owner):
    member = (await call(client, owner, "POST", "/invite", **INVITE)).json()["data"]
    response = await call(client, owner, "POST", f"/{member['id']}/resend-invite")
    assert response.is_success
    path = f"/{owner.membership_id}/resend-invite"
    response = await call(client, owner, "POST", path)
    assert response.json()["code"] == "MEMBERSHIP_STATUS"


async def test_deactivation_works_at_once_and_is_reversible(client, owner, employee):
    path = f"/{employee.membership_id}"
    response = await call(client, owner, "POST", f"{path}/deactivate")
    assert response.json()["data"]["status"] == "deactivated"
    assert (await call(client, employee, "GET", "")).json()["code"] == "NOT_A_MEMBER"
    response = await call(client, owner, "POST", f"{path}/deactivate")
    assert response.json()["code"] == "MEMBERSHIP_STATUS"

    response = await call(client, owner, "POST", f"{path}/reactivate")
    assert response.json()["data"]["status"] == "active"
    assert [r["code"] for r in response.json()["data"]["roles"]] == ["employee"]
    assert (await call(client, employee, "GET", "")).is_success
    response = await call(client, owner, "POST", f"{path}/reactivate")
    assert response.json()["code"] == "MEMBERSHIP_STATUS"


async def test_a_deactivated_invitation_is_still_an_invitation(client, owner):
    member = (await call(client, owner, "POST", "/invite", **INVITE)).json()["data"]
    await call(client, owner, "POST", f"/{member['id']}/deactivate")
    response = await call(client, owner, "POST", f"/{member['id']}/reactivate")
    assert response.json()["data"]["status"] == "invited"


async def test_the_last_owner_stays(client, owner):
    admin = await create_member(owner.tenant_id, "tenant_admin")
    path = f"/{owner.membership_id}"
    response = await call(client, owner, "POST", f"{path}/deactivate")
    assert response.json()["code"] == "OWN_ACCOUNT"
    response = await call(client, admin, "POST", f"{path}/deactivate")
    assert response.json()["code"] == "LAST_OWNER"
    response = await call(client, owner, "PUT", f"{path}/roles", role_ids=[])
    assert response.json()["code"] == "LAST_OWNER"

    second = await create_member(owner.tenant_id)
    response = await call(client, second, "PUT", f"{path}/roles", role_ids=[])
    assert response.json()["data"]["roles"] == []


async def test_role_changes_work_at_once(client, owner, employee):
    roles = await roles_by_code(client, owner)
    path = f"/{employee.membership_id}/roles"
    assert (await call(client, employee, "GET", "")).json()["meta"]["total"] == 1
    response = await call(
        client, owner, "PUT", path, role_ids=[roles["hr_officer"], roles["employee"]]
    )
    assert response.is_success
    # The widest scope of the two roles counts.
    assert (await call(client, employee, "GET", "")).json()["meta"]["total"] == 2
    inbox = await client.get("/api/v1/notifications", headers=employee.headers)
    assert [item["type"] for item in inbox.json()["data"]] == ["user.roles"]


async def test_nobody_can_give_more_than_they_have(client, owner, employee):
    admin = await create_member(owner.tenant_id, "tenant_admin")
    roles = await roles_by_code(client, owner)
    path = f"/{employee.membership_id}/roles"
    response = await call(client, admin, "PUT", path, role_ids=[roles["tenant_owner"]])
    assert response.json()["code"] == "GRANT_EXCEEDS_OWN"
    response = await call(client, admin, "PUT", path, role_ids=[str(uuid4())])
    assert response.json()["code"] == "ROLE_NOT_FOUND"


async def test_an_admin_cannot_take_the_owners_role(client, owner):
    admin = await create_member(owner.tenant_id, "tenant_admin")
    await create_member(owner.tenant_id)
    response = await call(
        client, admin, "PUT", f"/{owner.membership_id}/roles", role_ids=[]
    )
    assert response.json()["code"] == "GRANT_EXCEEDS_OWN"


async def test_missing_records(session):
    tenant_id, user = await create_tenant(), await create_user()
    with pytest.raises(UserNotFoundError):
        await UserService(session).get(uuid4())
    await set_tenant(session, tenant_id)
    members = MembershipService(session)
    with pytest.raises(MembershipStatusError):
        await members.activate_invited(uuid4())
    with pytest.raises(RoleNotFoundError):
        await members.add_owner(user.id, "no_such_role")
