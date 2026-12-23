import pytest
from sqlalchemy import text

from app.core.events import relay_outbox
from app.modules.notifications.services.email_service import EmailService
from app.modules.users.handlers import send_invite_email
from tests.factories import (
    PASSWORD,
    code_in,
    create_member,
    create_tenant,
    create_user,
    token_in,
)

NEW_PASSWORD = "another long password"


async def post(client, path: str, **body):
    return await client.post(f"/api/v1/auth/{path}", json=body)


async def collect_events(session) -> list:
    """What the relay would send to RabbitMQ."""
    events = []

    async def publish(event):
        events.append(event)

    await relay_outbox(session, publish)
    return events


async def deliver(session) -> None:
    for event in await collect_events(session):
        await send_invite_email(session, event)


async def test_password_reset(client, outbox):
    member = await create_member(await create_tenant(), "employee")
    response = await post(client, "password/forgot", email=member.email)
    assert response.status_code == 202
    token = token_in(outbox[0])
    response = await post(client, "password/reset", token=token, password=NEW_PASSWORD)
    assert response.is_success
    # Every session is over, so is the old password, and the link works once.
    response = await client.get("/api/v1/auth/me", headers=member.headers)
    assert response.json()["code"] == "INVALID_TOKEN"
    response = await post(client, "refresh", refresh_token=member.refresh_token)
    assert response.json()["code"] == "INVALID_REFRESH_TOKEN"
    for password, ok in ((PASSWORD, False), (NEW_PASSWORD, True)):
        response = await post(
            client, "login", identifier=member.email, password=password
        )
        assert response.is_success is ok
    response = await post(client, "password/reset", token=token, password=NEW_PASSWORD)
    assert response.json()["code"] == "INVALID_LINK"


async def test_forgot_password_does_not_reveal_accounts(client, outbox):
    known = await create_user()
    answers = [
        (await post(client, "password/forgot", email=email)).json()
        for email in (known.email, "nobody@example.com")
    ]
    assert answers[0] == answers[1]
    assert [message.to for message in outbox] == [known.email]


async def test_only_the_newest_reset_link_works(client, outbox):
    user = await create_user()
    for _ in range(2):
        await post(client, "password/forgot", email=user.email)
    old, new = map(token_in, outbox)
    response = await post(client, "password/reset", token=old, password=NEW_PASSWORD)
    assert response.json()["code"] == "INVALID_LINK"
    response = await post(client, "password/reset", token=new, password=NEW_PASSWORD)
    assert response.is_success


@pytest.fixture
async def owner():
    return await create_member(await create_tenant("Meghna Ltd"))


async def invite(client, owner, email: str = "karim@example.com"):
    response = await client.post(
        "/api/v1/users/invite",
        json={"email": email, "name": "Karim"},
        headers=owner.headers,
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


async def accept(client, token: str, **body):
    return await post(client, "invites/accept", token=token, accept_terms=True, **body)


async def test_invited_people_join_with_a_new_password(client, outbox, session, owner):
    assert (await invite(client, owner))["status"] == "invited"
    await deliver(session)
    assert outbox[0].subject == "Join Meghna Ltd on ERP-SoftQare"
    token = token_in(outbox[0])
    response = await accept(client, token)
    assert response.json()["code"] == "PASSWORD_REQUIRED"
    response = await accept(client, token, password=NEW_PASSWORD)
    assert response.is_success, response.text
    response = await post(
        client, "login", identifier="karim@example.com", password=NEW_PASSWORD
    )
    assert response.json()["data"]["status"] == "signed_in"
    # The person who sent the invitation hears about it.
    inbox = await client.get("/api/v1/notifications", headers=owner.headers)
    assert [item["type"] for item in inbox.json()["data"]] == ["user.joined"]


async def test_people_with_an_account_join_without_a_password(
    client, outbox, session, owner
):
    user = await create_user()
    await invite(client, owner, user.email)
    await deliver(session)
    assert (await accept(client, token_in(outbox[0]))).is_success
    response = await post(client, "login", identifier=user.email, password=PASSWORD)
    assert response.is_success


async def test_an_unproven_account_must_choose_a_new_password(
    client, outbox, session, owner
):
    """Someone else may have registered this address with a password they know."""
    squatter = await create_user(verified=False)
    await invite(client, owner, squatter.email)
    await deliver(session)
    token = token_in(outbox[0])
    assert (await accept(client, token)).json()["code"] == "PASSWORD_REQUIRED"
    assert (await accept(client, token, password=NEW_PASSWORD)).is_success
    response = await post(client, "login", identifier=squatter.email, password=PASSWORD)
    assert response.json()["code"] == "INVALID_CREDENTIALS"


async def test_an_invite_link_needs_a_tenant(client, outbox, session, owner):
    await invite(client, owner)
    await deliver(session)
    await session.execute(text("UPDATE one_time_links SET tenant_id = NULL"))
    await session.commit()
    response = await accept(client, token_in(outbox[0]))
    assert response.json()["code"] == "INVALID_LINK"


async def test_a_second_delivery_sends_no_second_email(client, outbox, session, owner):
    await invite(client, owner)
    (event,) = await collect_events(session)
    for _ in range(2):
        await send_invite_email(session, event)
    assert len(outbox) == 1


async def test_a_failed_email_is_tried_again(
    client, outbox, session, owner, monkeypatch
):
    async def fail(*_args, **_kwargs):
        raise ConnectionError

    await invite(client, owner)
    (event,) = await collect_events(session)
    with monkeypatch.context() as patch:
        patch.setattr(EmailService, "send", fail)
        with pytest.raises(ConnectionError):
            await send_invite_email(session, event)
    await send_invite_email(session, event)
    assert len(outbox) == 1


async def test_no_invite_email_after_deactivation(client, outbox, session, owner):
    member = await invite(client, owner)
    await client.post(f"/api/v1/users/{member['id']}/deactivate", headers=owner.headers)
    await deliver(session)
    assert outbox == []


async def test_the_code_is_in_the_subject(client, outbox, owner):
    await post(client, "login", identifier=owner.email, password=PASSWORD)
    assert outbox[0].to == owner.email
    assert code_in(outbox[0]) in outbox[0].subject


async def test_the_link_of_a_cancelled_invitation_stops_working(
    client, outbox, session, owner
):
    response = await client.post(
        "/api/v1/users/invite",
        json={"email": "gone@example.com", "name": "Gone"},
        headers=owner.headers,
    )
    await deliver(session)
    path = f"/api/v1/users/{response.json()['data']['id']}/cancel-invite"
    assert (await client.post(path, headers=owner.headers)).is_success
    response = await accept(client, token_in(outbox[0]), password=NEW_PASSWORD)
    assert response.json()["code"] == "MEMBERSHIP_STATUS"
