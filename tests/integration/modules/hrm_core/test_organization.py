from datetime import timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.tenancy import set_tenant
from app.core.timezone import today
from app.modules.hrm_core.models.organization_model import LegalEntity
from app.modules.hrm_core.services.organization_service import OrganizationService
from app.modules.tenants.services.tenant_service import TenantService
from tests.factories import create_member, create_tenant

PATHS = [
    "legal-entities",
    "branches",
    "departments",
    "designations",
    "grades",
    "cost-centres",
]


async def test_a_new_company_has_a_legal_entity_and_a_head_office(call, acme):
    entities = (await call(acme.owner, "GET", "/legal-entities"))["data"]
    assert [(e["name"], e["is_default"]) for e in entities] == [("Acme", True)]
    branches = (await call(acme.owner, "GET", "/branches"))["data"]
    assert [(b["name"], b["legal_entity"]["name"]) for b in branches] == [
        ("Head office", "Acme")
    ]


async def test_the_defaults_are_made_once(call, acme, session):
    await set_tenant(session, acme.owner.tenant_id)
    await OrganizationService(session).ensure_defaults("Acme")
    assert (await call(acme.owner, "GET", "/branches"))["meta"]["total"] == 1


async def test_the_database_allows_one_default(acme, session):
    await set_tenant(session, acme.owner.tenant_id)
    session.add(LegalEntity(tenant_id=acme.owner.tenant_id, name="B", is_default=True))
    with pytest.raises(IntegrityError):
        await session.flush()


@pytest.mark.parametrize(
    "path",
    [
        *PATHS,
        "org-chart",
        "departments/tree",
        "employees",
        "settings",
        "custom-fields",
        "document-types",
    ],
)
async def test_every_route_needs_the_module(call, session, path):
    tenant = await create_tenant()
    owner = await create_member(tenant)
    assert (await call(owner, "GET", f"/{path}"))["success"]
    await TenantService(session).revoke_module(tenant, "hrm")
    assert (await call(owner, "GET", f"/{path}"))["code"] == "MODULE_NOT_ENABLED"


async def test_who_may_read_and_change(call, acme):
    officer, employee = await acme.member("hr_officer"), await acme.member("employee")
    for path in PATHS:
        assert (await call(officer, "GET", f"/{path}"))["success"]
        assert (await call(employee, "GET", f"/{path}"))["code"] == "FORBIDDEN"
        assert (await call(officer, "POST", f"/{path}", {}))["code"] == "FORBIDDEN"
    manager = await acme.member("hr_manager")
    body = {"name": "Accounts", "code": "ACC"}
    assert (await call(manager, "POST", "/cost-centres", body))["success"]


async def test_companies_do_not_see_each_other(call, acme, other):
    mine = {
        item["id"] for item in (await call(acme.owner, "GET", "/departments"))["data"]
    }
    theirs = other.refs["department_id"]
    assert theirs not in mine
    body = {"name": "x", "code": "x"}
    assert (await call(acme.owner, "PUT", f"/departments/{theirs}", body))[
        "code"
    ] == "NOT_FOUND"
    answer = await call(
        acme.owner, "POST", "/departments", body | {"parent_id": theirs}
    )
    assert answer["code"] == "INVALID_REFERENCE"
    assert answer["errors"][0]["field"] == "parent_id"


async def test_codes_and_names_are_used_once(call, acme):
    body = {"name": "Ops", "code": "eng"}
    answer = await call(acme.owner, "POST", "/departments", body)
    assert (answer["code"], answer["errors"][0]["field"]) == ("ALREADY_EXISTS", "code")
    answer = await call(acme.owner, "POST", "/designations", {"name": "ENGINEERING"})
    assert (answer["code"], answer["errors"][0]["field"]) == ("ALREADY_EXISTS", "name")
    # Saving a record without a change is not a clash with itself.
    path = f"/departments/{acme.refs['department_id']}"
    assert (await call(acme.owner, "PUT", path, {"name": "Tech", "code": "ENG"}))[
        "success"
    ]


async def test_tax_numbers_come_back_masked(call, acme, audited, session):
    entity = acme.refs["legal_entity_id"]
    body = {"name": "Acme Ltd", "tin": "000000001234", "bin": "0000000019999"}
    saved = (await call(acme.owner, "PUT", f"/legal-entities/{entity}", body))["data"]
    assert (saved["tin"], saved["bin"]) == ("•••• 1234", "•••• 9999")
    # Left out or empty keeps the value: the form got it masked.
    body = {"name": "Acme Ltd", "bin": None}
    saved = (await call(acme.owner, "PUT", f"/legal-entities/{entity}", body))["data"]
    assert (saved["tin"], saved["bin"]) == ("•••• 1234", "•••• 9999")
    entries = await audited(acme.owner, "hrm.legal_entity.update")
    assert "000000001234" not in str(entries)
    await set_tenant(session, acme.owner.tenant_id)
    from sqlalchemy import text

    raw = await session.scalar(text("SELECT tin FROM legal_entities"))
    assert "1234" not in raw or len(raw) > 60


async def test_a_tax_number_is_cleared_by_its_own_action(call, acme, audited):
    path = f"/legal-entities/{acme.refs['legal_entity_id']}"
    body = {"name": "Acme Ltd", "tin": "000000001234", "bin": "0000000019999"}
    await call(acme.owner, "PUT", path, body)
    payroll = await acme.member("payroll_officer")
    refused = await call(payroll, "POST", f"{path}/clear-number", {"field": "bin"})
    assert refused["code"] == "FORBIDDEN"
    cleared = await call(acme.owner, "POST", f"{path}/clear-number", {"field": "bin"})
    assert (cleared["data"]["tin"], cleared["data"]["bin"]) == ("•••• 1234", None)
    [entry] = await audited(acme.owner, "hrm.legal_entity.number.clear")
    assert "bin" in str(entry["changes"])
    assert "9999" not in str(entry["changes"])


async def test_another_legal_entity_becomes_the_default(call, acme):
    made = await call(
        acme.owner, "POST", "/legal-entities", {"name": "Beta", "is_default": True}
    )
    entities = (await call(acme.owner, "GET", "/legal-entities"))["data"]
    assert {e["name"]: e["is_default"] for e in entities} == {
        "Acme": False,
        "Beta": True,
    }
    path = f"/legal-entities/{made['data']['id']}"
    answer = await call(acme.owner, "PUT", path, {"name": "Beta", "is_default": False})
    assert answer["code"] == "DEFAULT_LEGAL_ENTITY"
    assert (await call(acme.owner, "POST", f"{path}/archive"))[
        "code"
    ] == "DEFAULT_LEGAL_ENTITY"


async def test_departments_form_a_tree(call, acme):
    top = acme.refs["department_id"]
    web = await call(
        acme.owner,
        "POST",
        "/departments",
        {"name": "Web", "code": "WEB", "parent_id": top},
    )
    web = web["data"]["id"]
    body = {"name": "Engineering", "code": "ENG"}
    for parent in (web, top):
        answer = await call(
            acme.owner, "PUT", f"/departments/{top}", body | {"parent_id": parent}
        )
        assert answer["code"] == "DEPARTMENT_LOOP"
    tree = (await call(acme.owner, "GET", "/departments/tree"))["data"]
    assert {d["name"]: d["parent_id"] for d in tree} == {
        "Engineering": None,
        "Web": top,
    }


async def test_what_is_used_cannot_be_archived(call, acme):
    await acme.hire()
    for path, field in (
        ("branches", "branch_id"),
        ("departments", "department_id"),
        ("designations", "designation_id"),
    ):
        answer = await call(acme.owner, "POST", f"/{path}/{acme.refs[field]}/archive")
        assert answer["code"] == "IN_USE"
        assert answer["errors"] == [{"field": "employees", "message": "1"}]


async def test_a_planned_job_counts_as_use_and_a_past_one_does_not(call, acme):
    old = await call(acme.owner, "POST", "/departments", {"name": "Old", "code": "OLD"})
    new = await call(acme.owner, "POST", "/departments", {"name": "New", "code": "NEW"})
    old, new = old["data"]["id"], new["data"]["id"]
    person = await acme.hire(job={"department_id": old})
    job = acme.refs | {"employment_type": "permanent"}
    path = f"/employees/{person['id']}/job-history"
    past = {**job, "effective_from": "2026-02-01"}
    assert (await call(acme.owner, "POST", path, past))["success"]
    assert (await call(acme.owner, "POST", f"/departments/{old}/archive"))["success"]
    later = str(today() + timedelta(days=40))
    planned = {**job, "department_id": new, "effective_from": later}
    assert (await call(acme.owner, "POST", path, planned))["success"]
    assert (await call(acme.owner, "POST", f"/departments/{new}/archive"))[
        "code"
    ] == "IN_USE"
    # History still names the archived one.
    rows = (await call(acme.owner, "GET", path))["data"]
    assert [row["department"]["name"] for row in rows] == ["New", "Engineering", "Old"]


async def test_other_records_can_be_in_the_way_as_well(call, acme):
    grade = await call(
        acme.owner, "POST", "/grades", {"name": "Junior", "code": "G1", "rank": 1}
    )
    grade = grade["data"]["id"]
    await call(
        acme.owner, "POST", "/designations", {"name": "Tester", "grade_id": grade}
    )
    answer = await call(acme.owner, "POST", f"/grades/{grade}/archive")
    assert answer["errors"] == [{"field": "designations", "message": "1"}]
    entity = await call(acme.owner, "POST", "/legal-entities", {"name": "Beta"})
    entity = entity["data"]["id"]
    body = {"name": "Chattogram", "code": "CTG", "legal_entity_id": entity}
    await call(acme.owner, "POST", "/branches", body)
    answer = await call(acme.owner, "POST", f"/legal-entities/{entity}/archive")
    assert answer["errors"] == [{"field": "branches", "message": "1"}]


async def test_archive_and_restore(call, acme, audited):
    made = await call(
        acme.owner, "POST", "/cost-centres", {"name": "Sales", "code": "S"}
    )
    path = f"/cost-centres/{made['data']['id']}"
    assert (await call(acme.owner, "POST", f"{path}/archive"))["data"]["archived_at"]
    assert (await call(acme.owner, "GET", "/cost-centres"))["data"] == []
    archived = await call(acme.owner, "GET", "/cost-centres?state=archived")
    assert [c["name"] for c in archived["data"]] == ["Sales"]
    body = {"name": "D", "code": "D", "cost_centre_id": made["data"]["id"]}
    answer = await call(acme.owner, "POST", "/departments", body)
    assert answer["code"] == "INVALID_REFERENCE"
    assert (await call(acme.owner, "POST", f"{path}/restore"))["data"][
        "archived_at"
    ] is None
    assert len(await audited(acme.owner, "hrm.cost_centre.archive")) == 1


async def test_a_salary_range_goes_up(call, acme):
    body = {
        "name": "Senior",
        "code": "G5",
        "rank": 5,
        "salary_min": 9_000_000,
        "salary_max": 100,
    }
    assert (await call(acme.owner, "POST", "/grades", body))[
        "code"
    ] == "VALIDATION_ERROR"
    body["salary_max"] = 12_000_000
    assert (await call(acme.owner, "POST", "/grades", body))["data"][
        "salary_max"
    ] == 12_000_000


async def test_lists_search_sort_and_count(call, acme):
    await acme.hire()
    await call(acme.owner, "POST", "/departments", {"name": "Accounts", "code": "ACC"})
    names = [
        d["name"]
        for d in (await call(acme.owner, "GET", "/departments?sort=-name"))["data"]
    ]
    assert names == ["Engineering", "Accounts"]
    found = (await call(acme.owner, "GET", "/departments?search=eng"))["data"]
    assert [(d["name"], d["employee_count"]) for d in found] == [("Engineering", 1)]


async def test_the_org_chart_follows_the_reporting_lines(call, acme):
    boss = await acme.hire("Boss")
    await acme.hire("Dev", job={"manager_employee_id": boss["id"]})
    nodes = (await call(acme.owner, "GET", "/org-chart"))["data"]
    assert {n["name"]: n["manager_id"] for n in nodes} == {
        "Boss": None,
        "Dev": boss["id"],
    }
    assert nodes[0]["department"] == "Engineering"


async def test_a_logo(call, client, acme, monkeypatch):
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
    path = f"/legal-entities/{acme.refs['legal_entity_id']}/logo"
    file = {"file": ("x.png", b"\x89PNG\r\n\x1a\n", "image/png")}
    assert (await call(acme.owner, "PUT", path, files=file))["data"][
        "logo_url"
    ] == "https://img/x"
    assert (await call(acme.owner, "DELETE", path))["data"]["logo_url"] is None
