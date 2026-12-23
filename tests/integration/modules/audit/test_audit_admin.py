"""Filters, names and the Excel export of both audit logs."""

from datetime import timedelta
from io import BytesIO

import pytest
from openpyxl import load_workbook

from app.core.context import get_context
from app.core.tenancy import set_tenant
from app.core.timezone import utcnow
from app.modules.audit.services import audit_log_service
from app.modules.audit.services.audit_service import AuditService
from app.modules.rbac.constants import PlatformRole
from tests.factories import create_member, create_staff, create_tenant

LOGS = "/api/v1/audit-logs"
PLATFORM_LOGS = "/api/v1/platform/audit-logs"


@pytest.fixture
async def owner():
    return await create_member(await create_tenant())


async def record(session, member, action: str, **after) -> None:
    await set_tenant(session, member.tenant_id)
    get_context().actor_id = member.user_id
    await AuditService(session).record(action, "thing", None, after=after)
    await session.commit()


async def fetch(client, member, path: str = LOGS, **params):
    return await client.get(path, params=params, headers=member.headers)


async def test_entries_name_the_actor(client, session, owner):
    await record(session, owner, "test.one", name="x")
    log = (await fetch(client, owner)).json()["data"][0]
    assert (log["actor_name"], log["actor_email"]) == ("Test User", owner.email)


async def test_filter_by_actor(client, session, owner):
    admin = await create_member(owner.tenant_id, "tenant_admin")
    await record(session, owner, "test.one")
    await record(session, admin, "test.two")
    for params in ({"actor_id": str(admin.user_id)}, {"search": admin.email}):
        body = (await fetch(client, owner, **params)).json()
        assert [log["action"] for log in body["data"]] == ["test.two"], params
    assert (await fetch(client, owner, search="nobody")).json()["data"] == []


async def test_filter_by_date_and_sort(client, session, owner):
    await record(session, owner, "test.one")
    await record(session, owner, "test.two")
    hour = timedelta(hours=1)
    for params, total in (
        ({"created_from": (utcnow() - hour).isoformat()}, 2),
        ({"created_from": (utcnow() + hour).isoformat()}, 0),
        ({"created_to": (utcnow() - hour).isoformat()}, 0),
    ):
        body = (await fetch(client, owner, **params)).json()
        assert body["meta"]["total"] == total, params
    body = (await fetch(client, owner, sort="created_at")).json()
    assert [log["action"] for log in body["data"]] == ["test.one", "test.two"]


async def test_export(client, session, owner):
    await record(session, owner, "test.one", formula="=1+1", bad="a\x0bb")
    await record(session, owner, "test.two")
    response = await fetch(client, owner, f"{LOGS}/export", action="test.one")
    assert response.status_code == 200, response.text
    assert "spreadsheetml" in response.headers["content-type"]
    assert ".xlsx" in response.headers["content-disposition"]
    rows = list(load_workbook(BytesIO(response.content)).active.values)
    assert rows[0][0] == "Time (Asia/Dhaka)"
    assert len(rows) == 2
    assert rows[1][1:4] == ("Test User", owner.email, "test.one")
    # The export is an action too.
    log = (await fetch(client, owner)).json()["data"][0]
    assert log["action"] == "audit.log.export"


async def test_text_never_becomes_a_formula(client, session, owner):
    await record(session, owner, "=1+1")
    response = await fetch(client, owner, f"{LOGS}/export")
    cell = load_workbook(BytesIO(response.content)).active["D2"]
    assert (cell.value, cell.data_type) == ("=1+1", "s")


async def test_export_is_limited(client, session, owner, monkeypatch):
    monkeypatch.setattr(audit_log_service, "EXPORT_LIMIT", 1)
    await record(session, owner, "test.one")
    await record(session, owner, "test.two")
    response = await fetch(client, owner, f"{LOGS}/export")
    assert response.json()["code"] == "EXPORT_TOO_LARGE"


async def test_reading_does_not_include_exporting(client, session, owner):
    body = {"name": "Reader", "permissions": {"audit.log.read": "all"}}
    await client.post("/api/v1/roles", json=body, headers=owner.headers)
    reader = await create_member(owner.tenant_id, "custom-reader")
    assert (await fetch(client, reader)).is_success
    response = await fetch(client, reader, f"{LOGS}/export")
    assert response.json()["code"] == "FORBIDDEN"


async def test_exports_stay_inside_the_tenant(client, session, owner):
    stranger = await create_member(await create_tenant("Other"))
    await record(session, stranger, "test.secret")
    response = await fetch(client, owner, f"{LOGS}/export")
    rows = list(load_workbook(BytesIO(response.content)).active.values)
    assert len(rows) == 1
    params = {"actor_id": str(stranger.user_id)}
    assert (await fetch(client, owner, **params)).json()["data"] == []


async def test_platform_export(client, session, owner):
    boss, support = await create_staff(), await create_staff(PlatformRole.SUPPORT)
    response = await fetch(client, boss, f"{PLATFORM_LOGS}/export")
    assert response.is_success
    log = (await fetch(client, boss, PLATFORM_LOGS)).json()["data"][0]
    assert (log["action"], log["actor_email"]) == ("platform.audit.export", boss.email)
    for member in (owner, support):
        for path in (PLATFORM_LOGS, f"{PLATFORM_LOGS}/export"):
            assert (await fetch(client, member, path)).json()["code"] == "FORBIDDEN"


async def test_platform_entries_name_the_company(client, session):
    staff = await create_staff(PlatformRole.OWNER)
    tenant_id = await create_tenant()
    path = f"/api/v1/platform/tenants/{tenant_id}"
    reply = await client.post(
        f"{path}/suspend", json={"reason": "not paid"}, headers=staff.headers
    )
    assert reply.status_code == 200, reply.text
    name = reply.json()["data"]["name"]
    query = {"action": "platform.tenant.suspend"}
    body = (await fetch(client, staff, PLATFORM_LOGS, **query)).json()
    assert body["data"][0]["tenant_name"] == name
    export = await fetch(client, staff, f"{PLATFORM_LOGS}/export", **query)
    rows = list(load_workbook(BytesIO(export.content)).active.values)
    assert dict(zip(rows[0], rows[1], strict=True))["Company"] == name
