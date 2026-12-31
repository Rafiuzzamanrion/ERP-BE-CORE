from datetime import timedelta

import pytest

from app.core.config import settings
from app.core.timezone import today
from app.jobs.hrm_jobs import remind_expiring_documents
from app.modules.hrm_core.services.document_service import DocumentService
from app.modules.tenants.services.tenant_service import TenantService
from tests.factories import HRM_SETTINGS

PDF = b"%PDF-1.7 test"
TODAY = today()


def day(offset: int) -> str:
    return str(TODAY + timedelta(days=offset))


@pytest.fixture
async def types(call, acme) -> dict[str, str]:
    found = (await call(acme.owner, "GET", "/document-types"))["data"]
    return {t["name"]: t["id"] for t in found}


@pytest.fixture
def upload(call, acme, types):
    async def upload(
        person, kind="Contract", *, content=PDF, name="c.pdf", by=None, **form
    ):
        return await call(
            by or acme.owner,
            "POST",
            f"/employees/{person['id']}/documents",
            data={"document_type_id": types[kind], "title": "Paper"} | form,
            files={"file": (name, content, "application/x-lies")},
        )

    return upload


async def test_a_file_goes_to_the_private_bucket(call, acme, upload, files, audited):
    person = await acme.hire()
    document = (await upload(person, name="../c.exe", expires_on=day(5)))["data"]
    assert (document["file_name"], document["content_type"]) == (
        "c.pdf",
        "application/pdf",
    )
    assert (document["expiry"], document["days_left"]) == ("expiring", 5)
    [key] = files
    assert key.startswith(f"tenants/{acme.owner.tenant_id}/employees/{person['id']}/")
    assert files[key] == PDF
    # Neither the address nor the key of the file leaves the server this way.
    listed = await call(acme.owner, "GET", f"/employees/{person['id']}/documents")
    assert key not in str(listed)
    assert "http" not in str(listed)
    assert len(await audited(acme.owner, "hrm.document.create")) == 1
    detail = await call(acme.owner, "GET", f"/employees/{person['id']}")
    assert detail["data"]["can_delete"] is False
    answer = await call(acme.owner, "DELETE", f"/employees/{person['id']}")
    assert answer["code"] == "EMPLOYEE_NOT_DELETABLE"


async def test_wrong_files_are_refused(acme, upload, files, monkeypatch):
    person = await acme.hire()
    assert (await upload(person, content=b"MZ", name="cv.pdf"))[
        "code"
    ] == "INVALID_DOCUMENT"
    monkeypatch.setattr(settings, "DOCUMENT_MAX_BYTES", 5)
    assert (await upload(person))["code"] == "DOCUMENT_TOO_LARGE"
    assert files == {}


async def test_no_file_stays_behind_when_saving_fails(acme, upload, files, monkeypatch):
    person = await acme.hire()

    async def fail(*_args, **_options):
        raise RuntimeError

    monkeypatch.setattr(DocumentService, "_save", fail)
    assert (await upload(person))["code"] == "INTERNAL_ERROR"
    assert files == {}


async def test_what_a_type_asks_for(acme, upload):
    person = await acme.hire()
    answer = await upload(person, "Passport")
    assert {e["field"] for e in answer["errors"]} == {"number", "expires_on"}
    answer = await upload(person, issued_on=day(0), expires_on=day(-1))
    assert answer["errors"][0]["field"] == "expires_on"


async def test_every_view_and_download_is_audited(call, acme, upload, audited):
    person = await acme.hire()
    document = (await upload(person))["data"]
    path = f"/documents/{document['id']}/link"
    officer = await acme.member("hr_officer")
    for use, disposition in (("view", "inline"), ("download", "attachment")):
        link = (await call(officer, "POST", path, {"use": use}))["data"]
        assert "X-Amz-Expires=300" in link["url"]
        assert disposition in link["url"]
        [entry] = await audited(acme.owner, f"hrm.document.{use}")
        assert (entry["actor_id"], entry["entity_id"]) == (
            str(officer.user_id),
            document["id"],
        )


async def test_who_may_see_documents(call, acme, upload, other):
    dev = await acme.member("employee")
    mine = await acme.hire("Dev", user_id=str(dev.user_id))
    theirs = await acme.hire("Boss")
    own, foreign = (await upload(mine))["data"], (await upload(theirs))["data"]
    assert (await call(dev, "GET", f"/employees/{mine['id']}/documents"))["data"]
    assert (await call(dev, "POST", f"/documents/{own['id']}/link", {"use": "view"}))[
        "success"
    ]
    for member in (dev, other.owner):
        answer = await call(
            member, "POST", f"/documents/{foreign['id']}/link", {"use": "view"}
        )
        assert answer["code"] == "DOCUMENT_NOT_FOUND"
    assert (await upload(mine, by=dev))["code"] == "FORBIDDEN"


async def test_document_numbers_are_masked(call, acme, upload, audited):
    person = await acme.hire()
    document = (await upload(person, "NID", number="0000001234"))["data"]
    assert document["number"] == "•••• 1234"
    path = f"/documents/{document['id']}/reveal"
    assert (await call(await acme.member("hr_officer"), "POST", path))[
        "code"
    ] == "FORBIDDEN"
    assert (await call(acme.owner, "POST", path))["data"] == {"value": "0000001234"}
    assert len(await audited(acme.owner, "hrm.document.reveal")) == 1
    assert "0000001234" not in str(await audited(acme.owner, "hrm."))


async def test_a_document_number_is_cleared_unless_its_type_needs_one(
    call, acme, upload, audited
):
    person = await acme.hire()
    contract = (await upload(person, "Contract", number="0000001234"))["data"]
    path = f"/documents/{contract['id']}/clear-number"
    officer = await acme.member("hr_officer")
    assert (await call(officer, "POST", path))["code"] == "FORBIDDEN"
    assert (await call(acme.owner, "POST", path))["data"]["number"] is None
    [entry] = await audited(acme.owner, "hrm.document.number.clear")
    assert "1234" not in str(entry["changes"])

    nid = (await upload(person, "NID", number="0000001234"))["data"]
    answer = await call(acme.owner, "POST", f"/documents/{nid['id']}/clear-number")
    assert answer["code"] == "NUMBER_REQUIRED"


async def test_replacing_keeps_the_old_version(call, acme, upload, types, files):
    person = await acme.hire()
    first = (await upload(person))["data"]
    body = {"document_type_id": types["Contract"], "title": "New"}
    path = f"/documents/{first['id']}/replace"
    file = {"file": ("d.png", b"\x89PNG\r\n\x1a\n", "image/png")}
    second = (await call(acme.owner, "POST", path, data=body, files=file))["data"]
    assert (second["version"], second["title"]) == (2, "New")
    listed = (await call(acme.owner, "GET", f"/employees/{person['id']}/documents"))[
        "data"
    ]
    assert [d["id"] for d in listed] == [second["id"]]
    versions = (await call(acme.owner, "GET", f"/documents/{second['id']}/versions"))[
        "data"
    ]
    assert [d["version"] for d in versions] == [2, 1]
    assert len(files) == 2
    # Only the newest version can be replaced.
    answer = await call(acme.owner, "POST", path, data=body, files=file)
    assert answer["code"] == "DOCUMENT_REPLACED"


async def test_archive(call, acme, upload):
    person = await acme.hire()
    document = (await upload(person))["data"]
    path = f"/documents/{document['id']}"
    assert (await call(acme.owner, "POST", f"{path}/archive"))["success"]
    listing = f"/employees/{person['id']}/documents"
    assert (await call(acme.owner, "GET", listing))["data"] == []
    assert (
        len((await call(acme.owner, "GET", f"{listing}?state=archived"))["data"]) == 1
    )
    assert (await call(acme.owner, "POST", f"{path}/restore"))["success"]
    assert len((await call(acme.owner, "GET", listing))["data"]) == 1


@pytest.fixture
def inbox(client):
    async def inbox(member) -> list[dict]:
        response = await client.get("/api/v1/notifications", headers=member.headers)
        return [
            n for n in response.json()["data"] if n["type"] == "hrm.document.expiring"
        ]

    return inbox


async def test_reminders_come_once(call, acme, upload, inbox):
    lead, officer = await acme.member("employee"), await acme.member("hr_officer")
    boss = await acme.hire("Boss", user_id=str(lead.user_id))
    person = await acme.hire("Dev", job={"manager_employee_id": boss["id"]})
    await upload(person, title="Contract 2026", expires_on=day(7))
    await upload(person, expires_on=day(200))
    archived = (await upload(person, expires_on=day(7)))["data"]
    await call(acme.owner, "POST", f"/documents/{archived['id']}/archive")

    assert await remind_expiring_documents({}) == 1
    assert await remind_expiring_documents({}) == 0
    for member in (lead, officer, acme.owner):
        [message] = await inbox(member)
        assert "Contract 2026" in message["title"]
        assert "Dev" in message["body"]
        assert message["data"]["employee_id"] == person["id"]


async def test_reminders_by_email_if_the_company_wants(call, acme, upload, outbox):
    person = await acme.hire("Dev")
    await upload(person, expires_on=day(0))
    await remind_expiring_documents({})
    assert outbox == []
    body = HRM_SETTINGS | {"email_document_reminders": True}
    await call(acme.owner, "PUT", "/settings", body)
    await upload(person, title="Visa", expires_on=day(3))
    await remind_expiring_documents({})
    assert [m.to for m in outbox] == [acme.owner.email]
    assert "Visa" in outbox[0].subject
    assert f"/app/hrm/employees/{person['id']}/documents" in outbox[0].html


async def test_no_reminders_without_the_module(acme, upload, session):
    person = await acme.hire()
    await upload(person, expires_on=day(0))
    await TenantService(session).revoke_module(acme.owner.tenant_id, "hrm")
    assert await remind_expiring_documents({}) == 0
