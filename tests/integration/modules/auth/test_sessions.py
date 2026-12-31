from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import jwt
import pytest
from sqlalchemy import text

from app.core.config import settings
from app.core.security import create_access_token
from app.core.timezone import utcnow
from app.modules.auth.services.session_service import SessionService
from tests.factories import create_member, create_staff, create_tenant, create_user


async def refresh(client, token: str):
    return await client.post("/api/v1/auth/refresh", json={"refresh_token": token})


async def get_me(client, token: str):
    headers = {"Authorization": f"Bearer {token}"}
    return await client.get("/api/v1/auth/me", headers=headers)


@pytest.fixture
async def owner():
    return await create_member(await create_tenant())


async def test_refresh_gives_a_new_pair(client, owner):
    pair = (await refresh(client, owner.refresh_token)).json()["data"]
    assert pair["refresh_token"] != owner.refresh_token
    assert (await get_me(client, pair["access_token"])).is_success


async def test_reusing_a_refresh_token_ends_the_whole_session(client, owner):
    pair = (await refresh(client, owner.refresh_token)).json()["data"]
    stolen = await refresh(client, owner.refresh_token)
    assert stolen.json()["code"] == "REFRESH_TOKEN_REUSED"
    # The newest refresh token and the access tokens are dead as well.
    newest = await refresh(client, pair["refresh_token"])
    assert newest.json()["code"] == "INVALID_REFRESH_TOKEN"
    for token in (owner.access_token, pair["access_token"]):
        assert (await get_me(client, token)).json()["code"] == "INVALID_TOKEN"


async def test_refresh_tokens_are_stored_hashed(owner, session):
    stored = await session.scalar(text("SELECT token_hash FROM refresh_tokens"))
    assert owner.refresh_token not in stored


async def test_refresh_refuses_unknown_and_expired_tokens(client, owner, session):
    assert (await refresh(client, "nope")).json()["code"] == "INVALID_REFRESH_TOKEN"
    await session.execute(text("UPDATE refresh_tokens SET expires_at = now()"))
    await session.commit()
    response = await refresh(client, owner.refresh_token)
    assert response.json()["code"] == "INVALID_REFRESH_TOKEN"


async def test_disabled_accounts_lose_access_at_once(client, owner, session):
    await session.execute(text("UPDATE users SET is_active = false"))
    await session.commit()
    response = await refresh(client, owner.refresh_token)
    assert response.json()["code"] == "INVALID_REFRESH_TOKEN"
    response = await get_me(client, owner.access_token)
    assert response.json()["code"] == "INVALID_TOKEN"


async def test_logout_ends_the_session(client, owner):
    for token in (owner.refresh_token, "unknown"):
        response = await client.post(
            "/api/v1/auth/logout", json={"refresh_token": token}
        )
        assert response.is_success
    response = await get_me(client, owner.access_token)
    assert response.json()["code"] == "INVALID_TOKEN"
    response = await refresh(client, owner.refresh_token)
    assert response.json()["code"] == "INVALID_REFRESH_TOKEN"


async def test_bad_access_tokens_are_refused(client, owner):
    claims = jwt.decode(owner.access_token, options={"verify_signature": False})

    def sign(changes: dict, secret: str = settings.JWT_SECRET) -> str:
        return jwt.encode(claims | changes, secret, algorithm="HS256")

    for token in (
        "garbage",
        sign({}, "another-secret-another-secret-another"),
        sign({"typ": "other"}),
        sign({"sub": "not-a-uuid"}),
        sign({"sub": str(uuid4())}),
        sign({"tv": 99}),
        jwt.encode(claims, None, algorithm="none"),
    ):
        assert (await get_me(client, token)).json()["code"] == "INVALID_TOKEN"
    expired = sign({"exp": utcnow() - timedelta(seconds=1)})
    assert (await get_me(client, expired)).json()["code"] == "TOKEN_EXPIRED"
    assert (await client.get("/api/v1/auth/me")).json()["code"] == "UNAUTHORIZED"


async def test_switch_tenant(client, owner):
    other = await create_tenant("Other")
    user = SimpleNamespace(id=owner.user_id, email=owner.email)
    await create_member(other, "employee", user=user)

    async def switch(tenant_id, token):
        return await client.post(
            "/api/v1/auth/switch-tenant",
            json={"tenant_id": str(tenant_id), "refresh_token": token},
            headers=owner.headers,
        )

    response = await switch(await create_tenant("Strangers"), owner.refresh_token)
    assert response.json()["code"] == "NOT_A_MEMBER"
    colleague = await create_member(owner.tenant_id, "employee")
    response = await switch(other, colleague.refresh_token)
    assert response.json()["code"] == "INVALID_REFRESH_TOKEN"

    pair = (await switch(other, owner.refresh_token)).json()["data"]
    profile = (await get_me(client, pair["access_token"])).json()["data"]
    assert profile["tenant_id"] == str(other)
    # The rights of an owner do not come along.
    assert profile["permissions"] == dict.fromkeys(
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
    assert len(profile["tenants"]) == 2


async def test_roles_that_need_a_code_refuse_sessions_without_one(client):
    admin = await create_member(await create_tenant(), "tenant_admin", two_factor=False)
    response = await client.get("/api/v1/users", headers=admin.headers)
    assert response.json()["code"] == "TWO_FACTOR_REQUIRED"
    staff = await create_staff(two_factor=False)
    response = await client.get("/api/v1/platform/tenants", headers=staff.headers)
    assert response.json()["code"] == "TWO_FACTOR_REQUIRED"


async def test_people_without_a_tenant_cannot_use_tenant_routes(client):
    staff = await create_staff()
    response = await client.get("/api/v1/users", headers=staff.headers)
    assert response.json()["code"] == "NO_TENANT"


async def test_a_token_for_a_tenant_you_do_not_belong_to_is_refused(
    client, owner, session
):
    user = await create_user()
    token = create_access_token(
        user_id=user.id,
        tenant_id=owner.tenant_id,
        session_id=uuid4(),
        token_version=0,
        roles_version=0,
        two_factor=True,
    )
    response = await client.get(
        "/api/v1/users", headers={"Authorization": f"Bearer {token}"}
    )
    assert response.json()["code"] == "NOT_A_MEMBER"
    pair = await SessionService(session).start(
        user.id, owner.tenant_id, two_factor=True
    )
    claims = jwt.decode(pair.access_token, options={"verify_signature": False})
    assert claims["rv"] == 0
