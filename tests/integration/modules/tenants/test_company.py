"""Company settings, plans and their limits."""

import pytest

from app.core.config import settings
from app.integrations.storage import cloudinary
from app.integrations.storage.cloudinary import StoredImage
from app.modules.rbac.constants import PlatformRole
from tests.factories import create_member, create_staff, create_tenant

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20
CURRENT = "/api/v1/tenants/current"


@pytest.fixture
async def owner():
    return await create_member(await create_tenant())


@pytest.fixture
def images(monkeypatch):
    """Cloudinary, without the network."""
    calls = {"uploaded": [], "deleted": []}

    async def upload(content: bytes, folder: str) -> StoredImage:
        calls["uploaded"].append(folder)
        number = len(calls["uploaded"])
        return StoredImage(f"https://res.cloudinary.com/x/{number}.png", f"id{number}")

    async def delete(public_id: str) -> None:
        calls["deleted"].append(public_id)

    monkeypatch.setattr(settings, "CLOUDINARY_CLOUD_NAME", "x")
    monkeypatch.setattr(cloudinary, "upload_image", upload)
    monkeypatch.setattr(cloudinary, "delete_image", delete)
    return calls


async def platform(client, member, method: str, path: str, **body):
    return await client.request(
        method, f"/api/v1/platform{path}", json=body or None, headers=member.headers
    )


async def test_company_details(client, owner):
    data = (await client.get(CURRENT, headers=owner.headers)).json()["data"]
    assert data["plan"] == {"code": "trial", "name": "Trial"}
    assert (data["locale"], data["logo_url"]) == ("en", None)
    assert data["modules"][0]["valid_until"] == data["subscription"]["period_end"]


async def test_edit_the_company(client, owner):
    admin = await create_member(owner.tenant_id, "tenant_admin")
    body = {"name": "Acme Ltd", "timezone": "Asia/Tokyo", "locale": "en"}
    response = await client.patch(CURRENT, json=body, headers=admin.headers)
    data = response.json()["data"]
    assert {key: data[key] for key in body} == body
    # The address of the company does not change with its name.
    assert data["slug"] == "acme"
    logs = await client.get(
        "/api/v1/audit-logs?action=tenants.tenant.update", headers=owner.headers
    )
    assert logs.json()["data"][0]["changes"]["name"] == {
        "before": "Acme",
        "after": "Acme Ltd",
    }
    for wrong in ({"timezone": "Mars/Base"}, {"locale": "xx"}, {"slug": "x"}):
        response = await client.patch(CURRENT, json=wrong, headers=owner.headers)
        assert response.json()["code"] == "VALIDATION_ERROR"


async def test_employees_cannot_edit_the_company(client, owner, images):
    employee = await create_member(owner.tenant_id, "employee")
    for method, path, extra in (
        ("GET", "", {}),
        ("PATCH", "", {"json": {"name": "x"}}),
        ("PUT", "/logo", {"files": {"file": ("a.png", PNG)}}),
        ("DELETE", "/logo", {}),
    ):
        response = await client.request(
            method, CURRENT + path, headers=employee.headers, **extra
        )
        assert response.json()["code"] == "FORBIDDEN"
    assert images["uploaded"] == []


@pytest.mark.parametrize(
    ("path", "read", "field"),
    [
        (f"{CURRENT}/logo", CURRENT, lambda data: data["logo_url"]),
        (
            "/api/v1/users/me/avatar",
            "/api/v1/auth/me",
            lambda data: data["user"]["avatar_url"],
        ),
    ],
)
async def test_images_are_replaced_and_removed(
    client, owner, images, path, read, field
):
    async def current():
        response = await client.get(read, headers=owner.headers)
        return field(response.json()["data"])

    for number in (1, 2):
        response = await client.put(
            path, files={"file": ("a.png", PNG)}, headers=owner.headers
        )
        assert response.is_success, response.text
        assert await current() == f"https://res.cloudinary.com/x/{number}.png"
    assert images["deleted"] == ["id1"]
    assert (await client.delete(path, headers=owner.headers)).is_success
    assert await current() is None
    assert images["deleted"] == ["id1", "id2"]
    assert (await client.delete(path, headers=owner.headers)).is_success


async def test_a_leftover_file_does_not_undo_the_change(
    client, owner, images, monkeypatch
):
    async def fail(public_id: str) -> None:
        raise ConnectionError

    monkeypatch.setattr(cloudinary, "delete_image", fail)
    path = f"{CURRENT}/logo"
    await client.put(path, files={"file": ("a.png", PNG)}, headers=owner.headers)
    response = await client.delete(path, headers=owner.headers)
    assert response.json()["data"]["logo_url"] is None


async def test_only_real_images_are_accepted(client, owner, images):
    path = f"{CURRENT}/logo"
    for content, code in (
        (b"<svg onload=alert(1)>", "INVALID_IMAGE"),
        (PNG + b"0" * (5 * 1024 * 1024), "IMAGE_TOO_LARGE"),
    ):
        response = await client.put(
            path, files={"file": ("a.png", content)}, headers=owner.headers
        )
        assert response.json()["code"] == code
    assert images["uploaded"] == []


async def test_without_cloudinary_the_answer_is_clear(client, owner, monkeypatch):
    monkeypatch.setattr(settings, "CLOUDINARY_CLOUD_NAME", "")
    response = await client.put(
        f"{CURRENT}/logo", files={"file": ("a.png", PNG)}, headers=owner.headers
    )
    assert (response.status_code, response.json()["code"]) == (503, "IMAGES_DISABLED")


# --- Platform ----------------------------------------------------------------------


async def test_tenant_detail_counts_members(client, owner):
    staff = await create_staff()
    await create_member(owner.tenant_id, "employee")
    path = f"/tenants/{owner.tenant_id}"
    data = (await platform(client, staff, "GET", path)).json()["data"]
    assert data["member_count"] == 2
    assert data["plan"]["code"] == "trial"


async def test_list_tenants_by_plan_and_sort(client):
    staff = await create_staff()
    first, _ = await create_tenant("Beta"), await create_tenant("Alpha")
    path = f"/tenants/{first}/plan"
    await platform(client, staff, "PUT", path, plan_code="standard")
    body = (await platform(client, staff, "GET", "/tenants?plan=standard")).json()
    assert [(t["name"], t["plan"]["code"]) for t in body["data"]] == [
        ("Beta", "standard")
    ]
    body = (await platform(client, staff, "GET", "/tenants?sort=name")).json()
    assert [t["name"] for t in body["data"]] == ["Alpha", "Beta"]


async def test_change_plan_changes_modules_and_period(client, owner):
    staff = await create_staff()
    path = f"/tenants/{owner.tenant_id}"
    await platform(client, staff, "PUT", f"{path}/modules/pos", valid_until=None)
    await platform(
        client, staff, "PATCH", "/plans/standard", module_codes=["crm", "tasks"]
    )
    response = await platform(
        client, staff, "PUT", f"{path}/plan", plan_code="standard"
    )
    data = response.json()["data"]
    assert data["subscription"]["status"] == "active"
    modules = {m["module_code"]: m["status"] for m in data["modules"]}
    # HRM came with the old plan. POS was granted by hand, so it stays.
    assert modules == {
        "crm": "active",
        "tasks": "active",
        "hrm": "revoked",
        "pos": "active",
    }
    for plan, code in (("standard", "PLAN_UNCHANGED"), ("nope", "PLAN_NOT_FOUND")):
        response = await platform(client, staff, "PUT", f"{path}/plan", plan_code=plan)
        assert response.json()["code"] == code


async def test_edit_a_plan_and_seeds_keep_it(client, session):
    from app.seeds.run import seed

    staff = await create_staff()
    body = {
        "name": "Starter",
        "price_minor": 150000,
        "period_days": 60,
        "max_users": 5,
        "module_codes": ["hrm", "crm"],
    }
    response = await platform(client, staff, "PATCH", "/plans/standard", **body)
    assert {key: response.json()["data"][key] for key in body} == body
    await seed(session)
    plans = (await platform(client, staff, "GET", "/plans")).json()["data"]
    assert next(p for p in plans if p["code"] == "standard")["name"] == "Starter"
    logs = await platform(client, staff, "GET", "/audit-logs?action=platform.plan.edit")
    assert logs.json()["data"][0]["changes"]["max_users"]["after"] == 5
    for path, wrong, code in (
        ("/plans/standard", {"module_codes": ["rockets"]}, "UNKNOWN_MODULE"),
        ("/plans/nope", {"name": "x"}, "PLAN_NOT_FOUND"),
        ("/plans/standard", {"max_users": 0}, "VALIDATION_ERROR"),
    ):
        response = await platform(client, staff, "PATCH", path, **wrong)
        assert response.json()["code"] == code
    # A limit can be taken away again.
    response = await platform(
        client, staff, "PATCH", "/plans/standard", max_users=None, price_minor=None
    )
    assert response.json()["data"]["max_users"] is None


async def test_the_user_limit_of_a_plan(client, owner):
    staff = await create_staff()
    await platform(client, staff, "PATCH", "/plans/trial", max_users=2)
    users = "/api/v1/users"

    async def invite(number: int):
        body = {"email": f"n{number}@example.com", "name": "New"}
        return await client.post(f"{users}/invite", json=body, headers=owner.headers)

    member = (await invite(1)).json()["data"]
    assert (await invite(2)).json()["code"] == "USER_LIMIT_REACHED"
    path = f"{users}/{member['id']}"
    await client.post(f"{path}/cancel-invite", headers=owner.headers)
    assert (await invite(3)).is_success
    response = await client.post(f"{path}/reactivate", headers=owner.headers)
    assert response.json()["code"] == "USER_LIMIT_REACHED"


async def test_who_may_manage_plans(client, owner):
    path = f"/tenants/{owner.tenant_id}/plan"
    for role, allowed in ((PlatformRole.SUPPORT, False), (PlatformRole.BILLING, True)):
        staff = await create_staff(role)
        response = await platform(client, staff, "PUT", path, plan_code="standard")
        assert response.is_success is allowed
        response = await platform(client, staff, "PATCH", "/plans/trial", name="Trial")
        assert response.is_success is allowed
