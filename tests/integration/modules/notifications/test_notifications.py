import pytest
from sqlalchemy import text

from app.core.tenancy import set_tenant
from app.integrations.email import EmailMessage
from app.modules.notifications.services.email_service import EmailService
from app.modules.notifications.services.notification_service import NotificationService
from app.seeds.email_templates import EMAIL_TEMPLATES
from tests.factories import create_member, create_tenant

PATH = "/api/v1/notifications"


async def test_inbox(client, session, monkeypatch):
    emitted = []

    async def emit(user_id, event, data):
        emitted.append((user_id, event, data["title"]))

    monkeypatch.setattr(
        "app.modules.notifications.services.notification_service.emit_to_user", emit
    )
    owner = await create_member(await create_tenant())
    other = await create_member(owner.tenant_id, "employee")
    await set_tenant(session, owner.tenant_id)
    service = NotificationService(session)
    for title in ("First", "Second"):
        await service.notify(owner.user_id, type="test", title=title)
    assert emitted == [
        (owner.user_id, "notification", title) for title in ("First", "Second")
    ]

    async def get(path="", member=owner):
        return (await client.get(PATH + path, headers=member.headers)).json()

    items = (await get())["data"]
    assert [item["title"] for item in items] == ["Second", "First"]
    assert (await get("/unread-count"))["data"] == {"unread": 2}
    assert (await get(member=other))["data"] == []

    read = f"{PATH}/{items[0]['id']}/read"
    response = await client.post(read, headers=other.headers)
    assert response.json()["code"] == "NOT_FOUND"
    response = await client.post(read, headers=owner.headers)
    assert response.json()["data"]["read_at"]
    assert (await get("?unread_only=true"))["meta"]["total"] == 1
    await client.post(f"{PATH}/read-all", headers=owner.headers)
    assert (await get("/unread-count"))["data"] == {"unread": 0}


async def test_seeding_again_keeps_the_edits_of_an_admin(session, outbox):
    await session.execute(
        text(
            "UPDATE email_templates SET subject = 'Hi {{ name }}', html = '{{ name }}'"
        )
    )
    await session.commit()
    service = EmailService(session)
    await service.seed(EMAIL_TEMPLATES)
    await service.send(
        "password_reset", "a@b.com", name="<b>A</b>\nBcc: x@y.com", link="https://x"
    )
    sent: EmailMessage = outbox[0]
    assert sent.subject == "Hi <b>A</b> Bcc: x@y.com"
    assert sent.html.startswith("&lt;b&gt;A")


async def test_a_missing_template_is_an_error(session):
    with pytest.raises(LookupError, match="Run the seeds"):
        await EmailService(session).send("nope", "a@b.com")
