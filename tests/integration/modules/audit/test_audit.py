from app.modules.audit.services.audit_service import AuditService
from tests.factories import create_member, create_staff, create_tenant


async def test_changes_are_logged_with_who_what_and_where(client):
    owner = await create_member(await create_tenant())
    employee = await create_member(owner.tenant_id, "employee")
    response = await client.patch(
        f"/api/v1/users/{employee.membership_id}",
        json={"display_name": "Karim"},
        headers=owner.headers | {"X-Request-Id": "request-1234"},
    )
    assert response.headers["X-Request-Id"] == "request-1234"

    path = "/api/v1/audit-logs"
    response = await client.get(path, headers=owner.headers)
    log = response.json()["data"][0]
    assert log["action"] == "users.user.update"
    assert log["actor_id"] == str(owner.user_id)
    assert log["entity_id"] == str(employee.membership_id)
    assert log["changes"] == {"display_name": {"before": None, "after": "Karim"}}
    assert log["request_id"] == "request-1234"
    assert log["ip"]

    for query, total in (
        ("?action=users.user.update", 1),
        ("?action=nothing", 0),
        (f"?entity_type=user&entity_id={employee.membership_id}", 1),
    ):
        response = await client.get(path + query, headers=owner.headers)
        assert response.json()["meta"]["total"] == total

    response = await client.get(path, headers=employee.headers)
    assert response.json()["code"] == "FORBIDDEN"
    stranger = await create_member(await create_tenant("Other"))
    response = await client.get(path, headers=stranger.headers)
    assert response.json()["meta"]["total"] == 0


async def test_a_failed_action_leaves_no_log(client):
    owner = await create_member(await create_tenant())
    admin = await create_member(owner.tenant_id, "tenant_admin")
    await client.post(
        f"/api/v1/users/{owner.membership_id}/deactivate", headers=admin.headers
    )
    response = await client.get("/api/v1/audit-logs", headers=owner.headers)
    assert response.json()["meta"]["total"] == 0


async def test_platform_log_filters(session, client):
    staff = await create_staff()
    await AuditService(session).record_platform("test.action", "thing", None)
    await session.commit()
    response = await client.get(
        "/api/v1/platform/audit-logs?action=test.action", headers=staff.headers
    )
    assert response.json()["meta"]["total"] == 1
