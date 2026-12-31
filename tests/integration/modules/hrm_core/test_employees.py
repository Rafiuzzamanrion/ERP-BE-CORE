from datetime import timedelta

import pytest
from sqlalchemy import text

from app.core.tenancy import set_tenant
from app.core.timezone import today
from app.modules.hrm_core.models.employee_model import Employee
from tests.factories import HRM_SETTINGS

NID = "0000001234"
LATER = str(today() + timedelta(days=30))


async def link(acme, role: str, first_name: str, **job):
    """A member with this role who is also an employee."""
    member = await acme.member(role)
    person = await acme.hire(first_name, user_id=str(member.user_id), job=job)
    return member, person


async def names(call, member, query: str = "") -> set[str]:
    return {
        e["name"] for e in (await call(member, "GET", f"/employees{query}"))["data"]
    }


async def test_an_employee_gets_the_next_code_and_a_first_job(call, acme, session):
    first, second = (
        await acme.hire("Rahim", last_name="Uddin"),
        await acme.hire("Karim"),
    )
    assert (first["employee_code"], second["employee_code"]) == ("EMP-0001", "EMP-0002")
    assert first["name"] == "Rahim Uddin"
    assert first["job"]["department"]["name"] == "Engineering"
    assert (first["job"]["effective_from"], first["job"]["reason"]) == (
        "2026-01-01",
        "hire",
    )
    events = "SELECT payload FROM outbox_events WHERE type = 'hrm.employee.created'"
    payload = (await session.scalars(text(events))).first()
    assert payload == {"employee_id": first["id"]}


async def test_a_code_is_never_used_again(call, acme):
    person = await acme.hire()
    assert (await call(acme.owner, "DELETE", f"/employees/{person['id']}"))["success"]
    assert (await acme.hire())["employee_code"] == "EMP-0002"


async def test_a_code_that_somebody_has_is_skipped(call, acme):
    await acme.hire()
    pattern = HRM_SETTINGS | {"employee_code_pattern": "EMP-000{seq}"}
    # EMP-0002 comes next either way; going back to 1 is not possible.
    assert (await call(acme.owner, "PUT", "/settings", pattern))["success"]
    assert (await acme.hire())["employee_code"] == "EMP-0002"


async def test_scopes(call, acme):
    await link(acme, "employee", "Boss")
    _, lead_record = await link(acme, "employee", "Lead", manager_employee_id=None)
    dev, dev_record = await link(
        acme, "employee", "Dev", manager_employee_id=lead_record["id"]
    )
    everybody = {"Boss", "Lead", "Dev"}
    assert await names(call, await acme.member("hr_officer")) == everybody
    assert await names(call, await acme.member("payroll_officer")) == everybody
    assert await names(call, dev) == {"Dev"}
    assert (await call(dev, "GET", f"/employees/{dev_record['id']}"))["success"]
    for path in ("", "/job-history", "/contacts", "/documents"):
        answer = await call(dev, "GET", f"/employees/{lead_record['id']}{path}")
        assert answer["code"] == "EMPLOYEE_NOT_FOUND"
    # Somebody without an employee record sees nobody.
    assert await names(call, await acme.member("employee")) == set()
    assert (
        await call(dev, "PATCH", f"/employees/{dev_record['id']}", {"first_name": "X"})
    )["code"] == "FORBIDDEN"


@pytest.fixture
async def lead(call, acme, client):
    """Somebody who may see and edit their team, with one person two levels down."""
    role = await client.post(
        "/api/v1/roles",
        json={
            "name": "Team lead",
            "permissions": {"hrm.employee.read": "team", "hrm.employee.update": "team"},
        },
        headers=acme.owner.headers,
    )
    member, person = await link(acme, "employee", "Lead")
    await client.put(
        f"/api/v1/users/{member.membership_id}/roles",
        json={"role_ids": [role.json()["data"]["id"]]},
        headers=acme.owner.headers,
    )
    middle = await acme.hire("Middle", job={"manager_employee_id": person["id"]})
    deep = await acme.hire("Deep", job={"manager_employee_id": middle["id"]})
    await acme.hire("Stranger")
    return member, person, deep


async def test_a_team_is_everybody_below(call, acme, lead):
    member, person, deep = lead
    assert await names(call, member) == {"Lead", "Middle", "Deep"}
    path = f"/employees/{deep['id']}"
    assert (await call(member, "PATCH", path, {"first_name": "Deeper"}))["success"]
    # Nobody edits their own record this way, nor who has which account.
    own = f"/employees/{person['id']}"
    assert (await call(member, "PATCH", own, {"first_name": "X"}))[
        "code"
    ] == "EMPLOYEE_NOT_FOUND"
    link = {"user_id": str(member.user_id)}
    assert (await call(member, "PATCH", path, link))["code"] == "FORBIDDEN"
    # A planned move takes effect on its day, not before.
    job = acme.refs | {"employment_type": "permanent", "effective_from": LATER}
    assert (await call(acme.owner, "POST", f"{path}/job-history", job))["success"]
    assert "Deeper" in await names(call, member)


async def test_companies_do_not_see_each_other(call, acme, other):
    person = await other.hire()
    answer = await call(acme.owner, "GET", f"/employees/{person['id']}")
    assert answer["code"] == "EMPLOYEE_NOT_FOUND"
    assert await names(call, acme.owner) == set()
    body = {
        "first_name": "A",
        "join_date": "2026-01-01",
        "status": "active",
        "job": acme.refs
        | {"employment_type": "permanent", "manager_employee_id": person["id"]},
    }
    answer = await call(acme.owner, "POST", "/employees", body)
    assert answer["code"] == "INVALID_REFERENCE"
    assert answer["errors"][0]["field"] == "job.manager_employee_id"


async def test_personal_numbers_are_masked_and_every_look_is_audited(
    call, acme, audited, session
):
    person = await acme.hire(nid=NID, tin="000000005678", passport_number="a0000001")
    path = f"/employees/{person['id']}"
    assert person["nid"] == "•••• 1234"
    assert person["passport_number"] == "•••• 0001"
    officer = await acme.member("hr_officer")
    assert (await call(officer, "GET", path))["data"]["nid"] == "•••• 1234"
    assert (await call(officer, "POST", f"{path}/reveal", {"field": "nid"}))[
        "code"
    ] == "FORBIDDEN"
    assert await audited(acme.owner, "hrm.employee.reveal") == []

    manager = await acme.member("hr_manager")
    shown = await call(manager, "POST", f"{path}/reveal", {"field": "nid"})
    assert shown["data"] == {"value": NID}
    entries = await audited(acme.owner, "hrm.employee.reveal")
    assert [(e["actor_id"], e["entity_id"]) for e in entries] == [
        (str(manager.user_id), person["id"])
    ]
    assert "nid" in str(entries[0]["changes"])
    assert (await call(manager, "POST", f"{path}/reveal", {"field": "phone"}))[
        "code"
    ] == "VALIDATION_ERROR"

    await set_tenant(session, acme.owner.tenant_id)
    raw = (
        await session.execute(text("SELECT nid, nid_index, tin FROM employees"))
    ).one()
    assert all(value != NID for value in raw)


async def test_a_saved_number_is_cleared_only_by_its_own_action(call, acme, audited):
    person = await acme.hire(nid=NID, tin="000000005678")
    path = f"/employees/{person['id']}"
    # An empty field of a form means "keep it": the number came back masked.
    kept = await call(acme.owner, "PATCH", path, {"nid": None, "first_name": "Karim"})
    assert kept["data"]["nid"] == "•••• 1234"

    body = {"field": "nid"}
    officer = await acme.member("hr_officer")
    refused = await call(officer, "POST", f"{path}/clear-number", body)
    assert refused["code"] == "FORBIDDEN"

    cleared = await call(acme.owner, "POST", f"{path}/clear-number", body)
    assert cleared["data"]["nid"] is None
    assert cleared["data"]["tin"] == "•••• 5678"
    again = await call(acme.owner, "POST", f"{path}/clear-number", body)
    assert again["success"]
    entries = await audited(acme.owner, "hrm.employee.number.clear")
    assert [entry["entity_id"] for entry in entries] == [person["id"]]
    assert "nid" in str(entries[0]["changes"])
    assert "1234" not in str(entries[0]["changes"])
    # The blind index is gone too, so the number no longer finds the person.
    found = await call(acme.owner, "GET", f"/employees?search={NID}")
    assert found["data"] == []


async def test_a_change_of_a_number_is_logged_without_the_number(call, acme, audited):
    person = await acme.hire(nid=NID)
    path = f"/employees/{person['id']}"
    changes = {
        "nid": "0000009999",
        "phone": "01700000000",
        "date_of_birth": "1990-01-02",
    }
    assert (await call(acme.owner, "PATCH", path, changes))["data"][
        "nid"
    ] == "•••• 9999"
    entry = (await audited(acme.owner, "hrm.employee.update"))[0]["changes"]
    assert entry["nid"] == {"before": "[redacted]", "after": "[redacted]"}
    assert entry["phone"] == {"before": None, "after": "+8801700000000"}
    assert set(entry) == {"nid", "phone", "date_of_birth"}
    every = str(await audited(acme.owner, "hrm."))
    assert NID not in every
    assert "0000009999" not in every


async def test_events_never_hold_personal_values(call, acme, session):
    person = await acme.hire(nid=NID, phone="01700000000")
    path = f"/employees/{person['id']}"
    await call(acme.owner, "PATCH", path, {"nid": "0000009999", "first_name": "Secret"})
    rows = await session.execute(
        text(
            "SELECT type, payload FROM outbox_events WHERE type LIKE 'hrm.%' ORDER BY id"
        )
    )
    events = [tuple(row) for row in rows]
    assert events[-1] == (
        "hrm.employee.updated",
        {"employee_id": person["id"], "fields": ["first_name", "nid"]},
    )
    assert not any(v in str(events) for v in (NID, "9999", "Secret", "1700000000"))


async def test_nothing_is_written_without_a_change(call, acme, audited):
    person = await acme.hire(nid=NID)
    path = f"/employees/{person['id']}"
    assert (await call(acme.owner, "PATCH", path, {"first_name": "Rahim", "nid": NID}))[
        "success"
    ]
    assert await audited(acme.owner, "hrm.employee.update") == []


async def test_search(call, acme):
    await acme.hire(
        "Rahim",
        last_name="Uddin",
        nid=NID,
        work_email="ru@example.com",
        phone="01711111111",
    )
    await acme.hire("Karim", passport_number="A0000001")
    officer = await acme.member("hr_officer")
    for word in ("rahim udd", "EMP-0001", "RU@", "1711111"):
        assert await names(call, officer, f"?search={word}") == {"Rahim Uddin"}
    # A whole number finds its owner, but only for those who may see it.
    for number, name in ((NID, "Rahim Uddin"), ("a000-0001", "Karim")):
        assert await names(call, acme.owner, f"?search={number}") == {name}
        assert await names(call, officer, f"?search={number}") == set()
    assert await names(call, acme.owner, f"?search={NID[2:]}") == set()


async def test_filters_and_sorting(call, acme):
    made = await call(
        acme.owner, "POST", "/departments", {"name": "Sales", "code": "S"}
    )
    sales = made["data"]["id"]
    await acme.hire("Zara", job={"department_id": sales, "employment_type": "intern"})
    await acme.hire("Abul", status="probation", join_date="2026-03-01")
    for query, expected in {
        f"department_id={sales}": {"Zara"},
        "employment_type=intern": {"Zara"},
        "status=probation": {"Abul"},
        f"branch_id={acme.refs['branch_id']}": {"Zara", "Abul"},
        f"legal_entity_id={acme.refs['legal_entity_id']}&status=active": {"Zara"},
    }.items():
        assert await names(call, acme.owner, f"?{query}") == expected
    for sort, expected in {
        "name": ["Abul", "Zara"],
        "-employee_code": ["Abul", "Zara"],
        "join_date": ["Zara", "Abul"],
    }.items():
        body = await call(acme.owner, "GET", f"/employees?sort={sort}")
        assert [e["name"] for e in body["data"]] == expected


async def test_somebody_who_joins_later_is_listed_with_their_first_job(call, acme):
    person = await acme.hire("Later", join_date=LATER, status="onboarding")
    assert person["job"]["effective_from"] == LATER
    query = f"?department_id={acme.refs['department_id']}"
    assert await names(call, acme.owner, query) == {"Later"}


async def test_export(call, client, acme, audited):
    await acme.hire("=cmd", last_name="x")
    await acme.hire("রহিম")
    response = await client.get(
        "/api/v1/hrm/employees/export?columns=name,employee_code,department&sort=employee_code",
        headers=acme.owner.headers,
    )
    assert response.headers["content-type"].startswith("text/csv")
    assert response.content.decode("utf-8-sig").splitlines() == [
        "Name,Code,Department",
        "'=cmd x,EMP-0001,Engineering",
        "রহিম,EMP-0002,Engineering",
    ]
    entry = (await audited(acme.owner, "hrm.employee.export"))[0]["changes"]
    assert entry["rows"]["after"] == 2
    assert entry["columns"]["after"] == ["name", "employee_code", "department"]
    bad = await call(acme.owner, "GET", "/employees/export?columns=nid")
    assert bad["code"] == "VALIDATION_ERROR"


async def test_an_export_holds_only_what_the_person_may_see(client, acme):
    dev, _ = await link(acme, "employee", "Dev")
    await acme.hire("Boss")
    response = await client.get(
        "/api/v1/hrm/employees/export?columns=name", headers=dev.headers
    )
    assert response.content.decode("utf-8-sig").split() == ["Name", "Dev"]


async def test_an_account_belongs_to_one_employee(call, acme, other):
    member, _ = await link(acme, "employee", "Dev")
    body = {
        "first_name": "Twin",
        "join_date": "2026-01-01",
        "status": "active",
        "job": acme.refs | {"employment_type": "permanent"},
    }
    twin = await call(
        acme.owner, "POST", "/employees", body | {"user_id": str(member.user_id)}
    )
    assert (twin["code"], twin["errors"][0]["field"]) == ("ALREADY_EXISTS", "user_id")
    stranger = str(other.owner.user_id)
    answer = await call(acme.owner, "POST", "/employees", body | {"user_id": stranger})
    assert answer["code"] == "INVALID_REFERENCE"


async def test_a_mistake_can_be_deleted_for_a_day(call, acme, audited, session):
    person = await acme.hire()
    path = f"/employees/{person['id']}"
    assert person["can_delete"]
    contact = {"name": "Ma", "relation": "Mother", "phone": "01700000000"}
    await call(acme.owner, "POST", f"{path}/contacts", contact)
    await acme.hire("Dev", job={"manager_employee_id": person["id"]})
    answer = await call(acme.owner, "DELETE", path)
    assert (answer["code"], answer["errors"]) == (
        "IN_USE",
        [{"field": "employees", "message": "1"}],
    )

    fresh = await acme.hire("Fresh")
    assert (await call(acme.owner, "DELETE", f"/employees/{fresh['id']}"))["success"]
    assert len(await audited(acme.owner, "hrm.employee.delete")) == 1

    await set_tenant(session, acme.owner.tenant_id)
    old = await acme.hire("Old")
    await session.execute(
        text(
            "UPDATE employees SET created_at = created_at - interval '25 hours' WHERE id = :id"
        ),
        {"id": old["id"]},
    )
    await session.commit()
    path = f"/employees/{old['id']}"
    assert (await call(acme.owner, "GET", path))["data"]["can_delete"] is False
    assert (await call(acme.owner, "DELETE", path))["code"] == "EMPLOYEE_NOT_DELETABLE"


async def test_contacts(call, acme, audited):
    person = await acme.hire()
    path = f"/employees/{person['id']}/contacts"
    body = {"name": "Ma", "relation": "Mother", "phone": "01700000000"}
    contact = (await call(acme.owner, "POST", path, body))["data"]
    assert contact["phone"] == "+8801700000000"
    one = f"{path}/{contact['id']}"
    saved = await call(acme.owner, "PUT", one, body | {"name": "Amma"})
    assert saved["data"]["name"] == "Amma"
    assert [c["name"] for c in (await call(acme.owner, "GET", path))["data"]] == [
        "Amma"
    ]
    assert (await call(acme.owner, "DELETE", one))["success"]
    assert (await call(acme.owner, "DELETE", one))["code"] == "NOT_FOUND"
    assert len(await audited(acme.owner, "hrm.employee.contact.")) == 3


async def test_what_is_not_kept():
    """DECISION 27: no blacklist. ADR-035: no religion."""
    columns = " ".join(Employee.__table__.columns.keys())
    assert not any(word in columns for word in ("blacklist", "rehire", "religion"))


async def test_the_joining_date_moves_the_first_job_row(call, acme):
    person = await acme.hire()
    path = f"/employees/{person['id']}"
    moved = (await call(acme.owner, "PATCH", path, {"join_date": "2025-12-01"}))["data"]
    assert moved["job"]["effective_from"] == "2025-12-01"
    job = acme.refs | {"employment_type": "permanent", "effective_from": "2026-02-01"}
    await call(acme.owner, "POST", f"{path}/job-history", job)
    answer = await call(acme.owner, "PATCH", path, {"join_date": "2026-02-01"})
    assert (answer["code"], answer["errors"][0]["field"]) == (
        "INVALID_JOB_DATE",
        "join_date",
    )


async def test_a_photo(call, acme, monkeypatch):
    from app.core.config import settings
    from app.integrations.storage import cloudinary
    from app.integrations.storage.cloudinary import StoredImage

    async def upload(content, folder):
        return StoredImage("https://img/x", f"{folder}/x")

    async def delete(public_id):
        pass

    monkeypatch.setattr(settings, "CLOUDINARY_CLOUD_NAME", "x")
    monkeypatch.setattr(cloudinary, "upload_image", upload)
    monkeypatch.setattr(cloudinary, "delete_image", delete)
    person = await acme.hire()
    path = f"/employees/{person['id']}/photo"
    file = {"file": ("x.png", b"\x89PNG\r\n\x1a\n", "image/png")}
    assert (await call(acme.owner, "PUT", path, files=file))["data"]["photo_url"]
    assert (await call(acme.owner, "DELETE", path))["data"]["photo_url"] is None
