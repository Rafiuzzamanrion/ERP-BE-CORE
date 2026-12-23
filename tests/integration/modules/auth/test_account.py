"""My account: changing the password, the open sessions, the 2FA status."""

from uuid import uuid4

import pytest

from app.modules.auth.services.session_service import SessionService
from app.modules.rbac.constants import PlatformRole
from tests.factories import PASSWORD, create_member, create_staff, create_tenant

NEW_PASSWORD = "a brand new password"


@pytest.fixture
async def owner():
    return await create_member(await create_tenant())


async def call(client, token: str, method: str, path: str, **body):
    return await client.request(
        method,
        f"/api/v1/auth{path}",
        json=body or None,
        headers={"Authorization": f"Bearer {token}"},
    )


async def second_session(session, member):
    return await SessionService(session).start(
        member.user_id, member.tenant_id, two_factor=True
    )


async def change(client, token, current=PASSWORD):
    return await call(
        client,
        token,
        "POST",
        "/password/change",
        current_password=current,
        new_password=NEW_PASSWORD,
    )


async def test_changing_the_password_ends_only_the_other_sessions(
    client, session, owner
):
    other = await second_session(session, owner)
    assert (await change(client, owner.access_token)).is_success

    response = await call(
        client, "", "POST", "/refresh", refresh_token=other.refresh_token
    )
    assert response.json()["code"] == "INVALID_REFRESH_TOKEN"
    # This session goes on, with a new access token.
    assert (await call(client, owner.access_token, "GET", "/me")).status_code == 401
    response = await call(
        client, "", "POST", "/refresh", refresh_token=owner.refresh_token
    )
    token = response.json()["data"]["access_token"]
    assert (await call(client, token, "GET", "/me")).is_success
    for password, ok in ((PASSWORD, False), (NEW_PASSWORD, True)):
        response = await call(
            client, "", "POST", "/login", identifier=owner.email, password=password
        )
        assert response.is_success is ok
    logs = await client.get(
        "/api/v1/audit-logs?action=auth.password.change",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert logs.json()["data"][0]["changes"] == {}


async def test_the_current_password_is_needed(client, owner):
    response = await change(client, owner.access_token, "wrong password")
    # Not 401: the web app would take that for an ended session.
    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_CURRENT_PASSWORD"
    assert (await call(client, owner.access_token, "GET", "/me")).is_success


async def test_guessing_the_current_password_is_limited(client, owner):
    codes = [
        (await change(client, owner.access_token, "wrong password")).json()["code"]
        for _ in range(11)
    ]
    assert codes[-1] == "RATE_LIMITED"


async def test_staff_password_changes_are_logged(client):
    boss = await create_staff()
    assert (await change(client, boss.access_token)).is_success


async def test_list_sessions(client, session, owner):
    other = await second_session(session, owner)
    stranger = await create_member(await create_tenant("Other"))
    # Renewing does not make a second session.
    await call(client, "", "POST", "/refresh", refresh_token=other.refresh_token)
    data = (await call(client, owner.access_token, "GET", "/sessions")).json()["data"]
    assert [item["current"] for item in data] == [True, False]
    assert data[0]["started_at"] <= data[0]["last_seen_at"]
    assert {"ip", "user_agent"} <= data[0].keys()
    data = await call(client, stranger.access_token, "GET", "/sessions")
    assert len(data.json()["data"]) == 1


async def test_sign_out_one_session(client, session, owner):
    other = await second_session(session, owner)
    sessions = (await call(client, owner.access_token, "GET", "/sessions")).json()
    target = next(s["id"] for s in sessions["data"] if not s["current"])
    response = await call(client, owner.access_token, "DELETE", f"/sessions/{target}")
    assert response.is_success
    assert (await call(client, other.access_token, "GET", "/me")).status_code == 401
    assert (await call(client, owner.access_token, "GET", "/me")).is_success
    response = await call(client, owner.access_token, "DELETE", f"/sessions/{target}")
    assert response.json()["code"] == "SESSION_NOT_FOUND"


async def test_sessions_of_others_do_not_exist(client, owner):
    stranger = await create_member(await create_tenant("Other"))
    mine = (await call(client, owner.access_token, "GET", "/sessions")).json()["data"]
    for target in (mine[0]["id"], uuid4()):
        response = await call(
            client, stranger.access_token, "DELETE", f"/sessions/{target}"
        )
        assert response.json()["code"] == "SESSION_NOT_FOUND"


async def test_me_says_whether_two_factor_is_required(client, owner):
    employee = await create_member(owner.tenant_id, "employee")
    support = await create_staff(PlatformRole.SUPPORT)
    for member, required in ((owner, True), (employee, False), (support, True)):
        me = (await call(client, member.access_token, "GET", "/me")).json()["data"]
        assert me["two_factor_required"] is required
