import pytest
from sqlalchemy import text

from app.core.config import settings
from app.core.tenancy import set_tenant
from app.modules.auth.constants import CODE_LIMIT, CODE_MAX_ATTEMPTS
from app.modules.auth.services.two_factor_service import TwoFactorService
from app.modules.rbac.constants import PlatformRole
from tests.factories import (
    PASSWORD,
    code_in,
    create_member,
    create_staff,
    create_tenant,
    create_user,
)

REGISTER = {
    "company_name": "Padma Traders",
    "name": "Rahim",
    "email": "Rahim@Example.com",
    "phone": "01712345678",
    "password": "a long password",
    "accept_terms": True,
}


async def login(client, identifier: str, password: str = PASSWORD):
    return await client.post(
        "/api/v1/auth/login", json={"identifier": identifier, "password": password}
    )


async def start_challenge(client) -> tuple[str, str]:
    """Return the challenge id and the owner's email."""
    owner = await create_member(await create_tenant())
    data = (await login(client, owner.email)).json()["data"]
    return data["challenge_id"], owner.email


async def verify(client, challenge_id: str, code: str):
    return await client.post(
        "/api/v1/auth/2fa/verify", json={"challenge_id": challenge_id, "code": code}
    )


async def test_register_then_verify_gives_an_owner_with_a_trial(
    client, outbox, session
):
    response = await client.post("/api/v1/auth/register", json=REGISTER)
    assert response.status_code == 201, response.text
    challenge = response.json()["data"]
    assert challenge["status"] == "two_factor_required"
    assert challenge["email_hint"] == "r***@example.com"

    assert outbox[0].to == "rahim@example.com"
    response = await verify(client, challenge["challenge_id"], code_in(outbox[0]))
    token = response.json()["data"]["access_token"]
    response = await client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
    )
    profile = response.json()["data"]
    assert profile["user"]["phone"] == "+8801712345678"
    assert profile["tenants"][0]["slug"] == "padma-traders"
    assert profile["permissions"]["tenants.tenant.manage"] == "all"
    assert profile["modules"] == ["hrm"]

    consents = await session.scalars(text("SELECT document FROM consent_records"))
    assert set(consents) == {"terms", "privacy"}
    await set_tenant(session, profile["tenant_id"])
    actions = await session.scalars(text("SELECT action FROM audit_logs"))
    assert list(actions) == ["tenants.tenant.register", "auth.login.success"]


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"email": "taken@example.com"}, "EMAIL_TAKEN"),
        ({"phone": "+8801811111111"}, "PHONE_TAKEN"),
        ({"accept_terms": False}, "VALIDATION_ERROR"),
        ({"password": "short"}, "VALIDATION_ERROR"),
        ({"phone": "12"}, "VALIDATION_ERROR"),
        ({"surprise": 1}, "VALIDATION_ERROR"),
    ],
)
async def test_register_refuses(client, session, changes, code):
    first = REGISTER | {"email": "taken@example.com", "phone": "01811111111"}
    assert (await client.post("/api/v1/auth/register", json=first)).is_success
    response = await client.post("/api/v1/auth/register", json=REGISTER | changes)
    assert response.json()["code"] == code
    assert await session.scalar(text("SELECT count(*) FROM tenants")) == 1


async def test_owners_need_a_code_to_sign_in(client, outbox):
    owner = await create_member(await create_tenant())
    data = (await login(client, owner.email.upper())).json()["data"]
    assert data["status"] == "two_factor_required"
    assert "access_token" not in data
    response = await verify(client, data["challenge_id"], code_in(outbox[-1]))
    assert response.json()["data"]["status"] == "signed_in"


async def test_platform_staff_need_a_code_to_sign_in(client):
    staff = await create_staff(PlatformRole.BILLING)
    response = await login(client, staff.email)
    assert response.json()["data"]["status"] == "two_factor_required"


async def test_unverified_addresses_need_a_code_to_sign_in(client):
    user = await create_user(verified=False)
    response = await login(client, user.email)
    assert response.json()["data"]["status"] == "two_factor_required"


async def test_employees_sign_in_with_email_or_phone(client):
    employee = await create_member(await create_tenant(), "employee")
    response = await login(client, employee.email)
    assert response.json()["data"]["status"] == "signed_in"
    await client.patch(
        "/api/v1/users/me", json={"phone": "01912345678"}, headers=employee.headers
    )
    response = await login(client, "+880 1912-345678")
    assert response.json()["data"]["status"] == "signed_in"


@pytest.mark.parametrize(
    "identifier", ["nobody@example.com", "01512345678", "not@valid", "???"]
)
async def test_unknown_accounts_look_like_a_wrong_password(client, identifier):
    user = await create_user()
    wrong = await login(client, user.email, "wrong password")
    unknown = await login(client, identifier)
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["code"] == unknown.json()["code"] == "INVALID_CREDENTIALS"


async def test_login_is_limited_per_account(client, monkeypatch):
    user = await create_user()
    monkeypatch.setattr("app.modules.auth.services.auth_service.LOGIN_LIMIT", (2, 60))
    for _ in range(2):
        assert (await login(client, user.email, "wrong")).status_code == 401
    response = await login(client, user.email)
    assert response.json()["code"] == "RATE_LIMITED"
    assert int(response.headers["Retry-After"]) <= 60


async def test_wrong_codes_lock_the_challenge(client, outbox):
    challenge, _ = await start_challenge(client)
    right = code_in(outbox[-1])
    wrong = "000000" if right != "000000" else "111111"
    codes = [
        (await verify(client, challenge, wrong)).json()["code"]
        for _ in range(CODE_MAX_ATTEMPTS)
    ]
    assert codes == ["INVALID_CODE"] * (CODE_MAX_ATTEMPTS - 1) + ["CODE_LOCKED"]
    assert (await verify(client, challenge, right)).json()["code"] == "CODE_LOCKED"


async def test_a_code_works_once(client, outbox, session):
    challenge, _ = await start_challenge(client)
    code = code_in(outbox[-1])
    assert (await verify(client, challenge, code)).is_success
    assert (await verify(client, challenge, code)).json()["code"] == "CODE_LOCKED"
    # A late job must not send another code for it either.
    await TwoFactorService(session).send_code(challenge)
    assert len(outbox) == 1


async def test_codes_are_limited_across_challenges(client, outbox, monkeypatch):
    assert CODE_LIMIT[0] > CODE_MAX_ATTEMPTS
    monkeypatch.setattr(
        "app.modules.auth.services.two_factor_service.CODE_LIMIT", (1, 60)
    )
    challenge, email = await start_challenge(client)
    assert (await verify(client, challenge, code_in(outbox[-1]))).is_success
    challenge = (await login(client, email)).json()["data"]["challenge_id"]
    response = await verify(client, challenge, code_in(outbox[-1]))
    assert response.json()["code"] == "RATE_LIMITED"


async def test_codes_expire(client, outbox, session):
    challenge, _ = await start_challenge(client)
    await session.execute(text("UPDATE two_factor_challenges SET expires_at = now()"))
    await session.commit()
    response = await verify(client, challenge, code_in(outbox[-1]))
    assert response.json()["code"] == "CODE_EXPIRED"


async def test_resend_replaces_the_code(client, outbox):
    challenge, _ = await start_challenge(client)
    for given in (challenge, "00000000-0000-0000-0000-000000000000"):
        response = await client.post(
            "/api/v1/auth/2fa/resend", json={"challenge_id": given}
        )
        assert response.is_success
    assert len(outbox) == 2
    assert (await verify(client, challenge, code_in(outbox[-1]))).is_success


async def test_disabled_accounts_cannot_sign_in(client, outbox, session):
    challenge, email = await start_challenge(client)
    await session.execute(text("UPDATE users SET is_active = false"))
    await session.commit()
    for response in (
        await login(client, email),
        await verify(client, challenge, code_in(outbox[-1])),
    ):
        assert response.json()["code"] == "INVALID_CREDENTIALS"


@pytest.mark.parametrize(("enabled", "status"), [(False, 404), (True, 501)])
async def test_google_is_a_stub(client, monkeypatch, enabled, status):
    monkeypatch.setattr(settings, "GOOGLE_SIGN_IN_ENABLED", enabled)
    response = await client.post("/api/v1/auth/google", json={"id_token": "x"})
    assert response.status_code == status
