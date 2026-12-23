"""Sign-in events in the audit logs (ADR-028)."""

import pytest
from sqlalchemy import text

from app.core.tenancy import set_tenant
from app.modules.auth.constants import CODE_MAX_ATTEMPTS
from tests.factories import (
    PASSWORD,
    code_in,
    create_member,
    create_staff,
    create_tenant,
    create_user,
)

LOGS = "/api/v1/audit-logs"
PLATFORM_LOGS = "/api/v1/platform/audit-logs"


@pytest.fixture
async def owner():
    return await create_member(await create_tenant())


async def post(client, path: str, member=None, **body):
    headers = member.headers if member else {}
    return await client.post(f"/api/v1/auth{path}", json=body, headers=headers)


async def login(client, identifier: str, password: str = PASSWORD):
    return await post(client, "/login", identifier=identifier, password=password)


async def entries(client, reader, path: str = LOGS, **params) -> list[dict]:
    query = {"action": "auth."} | params
    response = await client.get(path, params=query, headers=reader.headers)
    assert response.is_success, response.text
    return response.json()["data"]


async def test_a_sign_in_is_logged_in_the_company(client, owner):
    employee = await create_member(owner.tenant_id, "employee")
    assert (await login(client, employee.email)).is_success
    (log,) = await entries(client, owner)
    assert log["action"] == "auth.login.success"
    assert log["actor_email"] == employee.email
    assert (log["entity_type"], log["entity_id"]) == ("user", str(employee.user_id))
    assert log["changes"].keys() == {"session"}


async def test_a_sign_in_with_a_code_is_logged_once_it_succeeds(client, owner, outbox):
    challenge = (await login(client, owner.email)).json()["data"]["challenge_id"]
    assert await entries(client, owner) == []
    code = code_in(outbox[-1])
    assert (
        await post(client, "/2fa/verify", challenge_id=challenge, code=code)
    ).is_success
    assert [e["action"] for e in await entries(client, owner)] == ["auth.login.success"]


async def test_a_failed_sign_in_names_the_account_but_no_actor(client, owner):
    employee = await create_member(owner.tenant_id, "employee")
    assert (await login(client, employee.email, "not the password")).status_code == 401
    (log,) = await entries(client, owner)
    assert log["action"] == "auth.login.failure"
    # Whoever typed it was not proven to be this person.
    assert (log["actor_id"], log["actor_name"]) == (None, None)
    assert (log["entity_name"], log["entity_email"]) == ("Test User", employee.email)
    assert log["changes"] == {"reason": {"before": None, "after": "wrong_password"}}
    # The search finds it by the account too.
    assert len(await entries(client, owner, search=employee.email)) == 1
    assert await entries(client, owner, search="nobody") == []


async def test_no_password_or_code_is_stored(client, owner, session, outbox):
    await login(client, owner.email, "hunter2-hunter2")
    await login(client, "hunter2-typed-as-email", "hunter2-hunter2")
    challenge = (await login(client, owner.email)).json()["data"]["challenge_id"]
    wrong = "000000" if code_in(outbox[-1]) != "000000" else "111111"
    await post(client, "/2fa/verify", challenge_id=challenge, code=wrong)
    await set_tenant(session, owner.tenant_id)
    for table, rows in (("audit_logs", 2), ("platform_audit_logs", 1)):
        stored = list(await session.scalars(text(f"SELECT t::text FROM {table} t")))
        assert len(stored) == rows
        assert not any("hunter2" in row or wrong in row for row in stored)


async def test_unknown_accounts_look_the_same_and_go_to_the_platform_log(client, owner):
    known = await login(client, owner.email, "not the password")
    unknown = await login(client, "nobody@example.com", "not the password")
    assert known.status_code == unknown.status_code
    bodies = [r.json() | {"request_id": ""} for r in (known, unknown)]
    assert bodies[0] == bodies[1]
    boss = await create_staff()
    (log,) = await entries(client, boss, PLATFORM_LOGS)
    assert log["action"] == "auth.login.failure"
    assert log["entity_id"] is None
    # Not even the address: people type passwords into the wrong field.
    assert log["changes"]["reason"]["after"] == "unknown_account"


async def test_disabled_accounts_are_logged_as_such(client, owner, session):
    employee = await create_member(owner.tenant_id, "employee")
    await session.execute(
        text("UPDATE users SET is_active = false WHERE id = :id"),
        {"id": employee.user_id},
    )
    await session.commit()
    await login(client, employee.email)
    (log,) = await entries(client, owner)
    assert log["changes"]["reason"]["after"] == "disabled_account"


async def test_wrong_codes_and_the_lockout_are_logged(client, owner, outbox):
    challenge = (await login(client, owner.email)).json()["data"]["challenge_id"]
    wrong = "000000" if code_in(outbox[-1]) != "000000" else "111111"
    for _ in range(CODE_MAX_ATTEMPTS):
        await post(client, "/2fa/verify", challenge_id=challenge, code=wrong)
    actions = [log["action"] for log in await entries(client, owner)]
    assert actions == ["auth.code.lockout"] + ["auth.code.failure"] * (
        CODE_MAX_ATTEMPTS - 1
    )


async def test_the_limit_across_codes_is_a_lockout_too(
    client, owner, outbox, monkeypatch
):
    monkeypatch.setattr(
        "app.modules.auth.services.two_factor_service.CODE_LIMIT", (0, 60)
    )
    challenge = (await login(client, owner.email)).json()["data"]["challenge_id"]
    response = await post(
        client, "/2fa/verify", challenge_id=challenge, code=code_in(outbox[-1])
    )
    assert response.json()["code"] == "RATE_LIMITED"
    (log,) = await entries(client, owner)
    assert log["action"] == "auth.code.lockout"


async def test_signing_out_is_logged_once(client, owner):
    for _ in range(2):
        await post(client, "/logout", refresh_token=owner.refresh_token)
    await post(client, "/logout", refresh_token="unknown")
    reader = await create_member(owner.tenant_id, "tenant_admin")
    (log,) = await entries(client, reader)
    assert log["action"] == "auth.session.logout"
    assert log["actor_email"] == owner.email


async def test_reuse_of_a_refresh_token_is_logged(client, owner):
    for _ in range(2):
        response = await post(client, "/refresh", refresh_token=owner.refresh_token)
    assert response.json()["code"] == "REFRESH_TOKEN_REUSED"
    reader = await create_member(owner.tenant_id, "tenant_admin")
    (log,) = await entries(client, reader)
    assert log["action"] == "auth.session.reuse"
    assert log["entity_email"] == owner.email
    assert log["actor_id"] is None


async def test_switching_is_logged_only_where_the_person_goes(client, owner):
    other = await create_tenant("Other")
    user = await create_user()
    first = await create_member(owner.tenant_id, "employee", user=user)
    await create_member(other, "employee", user=user)
    response = await post(
        client,
        "/switch-tenant",
        first,
        refresh_token=first.refresh_token,
        tenant_id=str(other),
    )
    assert response.is_success
    # The first company must not learn that this person has another one.
    assert await entries(client, owner) == []
    boss = await create_member(other)
    (log,) = await entries(client, boss)
    assert log["action"] == "auth.tenant.switch"
    assert log["actor_email"] == user.email
    assert str(owner.tenant_id) not in str(log)


async def test_ending_another_session_is_logged(client, owner):
    employee = await create_member(owner.tenant_id, "employee")
    tokens = (await login(client, employee.email)).json()["data"]
    sessions = await client.get("/api/v1/auth/sessions", headers=employee.headers)
    target = next(s["id"] for s in sessions.json()["data"] if not s["current"])
    path = f"/api/v1/auth/sessions/{target}"
    assert (await client.delete(path, headers=employee.headers)).is_success
    log = (await entries(client, owner))[0]
    assert log["action"] == "auth.session.end"
    assert (log["entity_type"], log["entity_id"]) == ("session", target)
    assert log["actor_email"] == employee.email
    assert tokens["refresh_token"] not in str(log)
    # Refused, so not logged.
    await client.delete(path, headers=employee.headers)
    assert len(await entries(client, owner, action="auth.session.end")) == 1


async def test_platform_staff_are_logged_in_the_platform_log(client, outbox):
    boss = await create_staff()
    await login(client, boss.email, "not the password")
    challenge = (await login(client, boss.email)).json()["data"]["challenge_id"]
    data = (
        await post(
            client, "/2fa/verify", challenge_id=challenge, code=code_in(outbox[-1])
        )
    ).json()["data"]
    headers = {"Authorization": f"Bearer {data['access_token']}"}
    sessions = await client.get("/api/v1/auth/sessions", headers=headers)
    target = next(s["id"] for s in sessions.json()["data"] if not s["current"])
    reader = await create_staff()
    await client.delete(f"/api/v1/auth/sessions/{target}", headers=headers)
    await post(client, "/logout", refresh_token=data["refresh_token"])
    actions = [log["action"] for log in await entries(client, reader, PLATFORM_LOGS)]
    assert actions == [
        "auth.session.logout",
        "auth.session.end",
        "auth.login.success",
        "auth.login.failure",
    ]


async def test_companies_do_not_see_each_others_sign_ins(client, owner):
    stranger = await create_member(await create_tenant("Other"))
    await login(client, stranger.email, "not the password")
    assert await entries(client, owner) == []


async def test_the_prefix_filter_takes_no_wildcards(client, owner):
    await login(client, owner.email, "not the password")
    assert await entries(client, owner, action="%.") == []
    assert await entries(client, owner, action="auth") == []
