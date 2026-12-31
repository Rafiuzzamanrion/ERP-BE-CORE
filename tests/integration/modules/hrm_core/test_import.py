import io
from datetime import timedelta
from uuid import UUID

import pytest
from openpyxl import Workbook, load_workbook
from sqlalchemy import func, select, text, update

from app.core.config import settings
from app.core.database import session_factory
from app.core.events import OutboxEvent
from app.core.excel import build_xlsx
from app.core.tenancy import set_tenant
from app.core.timezone import utcnow
from app.jobs.hrm_jobs import clean_employee_imports, import_employees
from app.modules.hrm_core.models.employee_model import Employee
from app.modules.hrm_core.models.import_model import EmployeeImport
from app.modules.hrm_core.services.employee_service import EmployeeService

NID = "1234567890"
HEADINGS = {
    "First name *": 10,
    "Joining date *": 10,
    "Status": 10,
    "Employment type": 10,
    "Branch": 10,
    "Department": 10,
    "Designation": 10,
    "Employee code": 10,
    "Manager": 10,
    "NID": 10,
    "Work email": 10,
}


def line(name: str | None, code=None, manager=None, nid=None, email=None) -> list:
    base = [name, "2026-01-01", "Active", "Permanent", "HO", "ENG", "Engineering"]
    return [*base, code, manager, nid, email]


THREE_GOOD_TWO_BAD = [
    line("Worker", "W-1", "L-1", NID, "worker@example.com"),
    line("Lead", "L-1"),
    line("Auto"),
    line(None, "X-1", nid="99"),
    line("Lost", "X-2", "nobody"),
]


@pytest.fixture(autouse=True)
def told(monkeypatch) -> list[dict]:
    """What the browser hears over the socket."""
    sent = []

    async def emit(_user_id, _event, data) -> None:
        sent.append(data)

    monkeypatch.setattr(
        "app.modules.hrm_core.services.import_service.emit_to_user", emit
    )
    return sent


@pytest.fixture
async def officer(acme):
    return await acme.member("hr_officer")


@pytest.fixture
def upload(call, officer):
    async def upload(rows=THREE_GOOD_TWO_BAD, *, by=None, content=None, name="a.xlsx"):
        content = content or build_xlsx("Employees", HEADINGS, rows).read()
        files = {"file": (name, content)}
        return await call(by or officer, "POST", "/imports", files=files)

    return upload


@pytest.fixture
def run(call, officer):
    async def run(made: dict) -> dict:
        """Start it, let the job finish, and read what became of it."""
        path = f"/imports/{made['id']}"
        started = await call(officer, "POST", f"{path}/start")
        assert started["success"], started
        return (await call(officer, "GET", path))["data"]

    return run


async def change(owner, statement) -> None:
    async with session_factory() as session:
        await set_tenant(session, owner.tenant_id)
        await session.execute(statement)
        await session.commit()


async def count_employees(owner) -> int:
    async with session_factory() as session:
        await set_tenant(session, owner.tenant_id)
        return await session.scalar(select(func.count()).select_from(Employee))


async def branch_code(call, acme) -> str:
    return (await call(acme.owner, "GET", "/branches"))["data"][0]["code"]


@pytest.fixture(autouse=True)
async def head_office(call, acme):
    assert await branch_code(call, acme) == "HO"


async def test_the_template(client, officer, acme, call):
    field = {"label": "Shirt", "type": "select", "options": ["S"], "required": True}
    assert (await call(acme.owner, "POST", "/custom-fields", field))["success"]
    path = "/api/v1/hrm/imports/template"
    answer = await client.get(path, headers=officer.headers)
    book = load_workbook(io.BytesIO(answer.content))
    headings = [cell.value for cell in book["Employees"][1]]
    assert headings[-1] == "Shirt *"
    codes = {cell.value for row in book["Codes"] for cell in row}
    assert {"HO", "ENG", "Engineering", "Part time"} <= codes


async def test_check_first_then_import(
    upload, run, call, officer, acme, audited, told, files, jobs
):
    checked = await upload()
    data = checked["data"]
    assert (data["status"], data["can_start"]) == ("validated", True)
    assert [data[f"{k}_rows"] for k in ("total", "valid", "error")] == [5, 3, 2]
    assert await count_employees(acme.owner) == 0
    assert len(files) == 1

    path = f"/imports/{data['id']}"
    rows = (await call(officer, "GET", f"{path}/rows?level=error"))["data"]
    assert [(r["row"], r["employee_code"]) for r in rows] == [(5, "X-1"), (6, "X-2")]
    assert {m["column"] for m in rows[0]["messages"]} == {"first_name", "nid"}
    assert (await call(officer, "GET", f"{path}/rows?level=warning"))["data"] == []

    assert (await run(data))["status"] == "done"
    assert jobs == ["import_employees"]
    assert told[-1] == {
        "import_id": data["id"],
        "done": 3,
        "total": 3,
        "status": "done",
    }
    people = (await call(acme.owner, "GET", "/employees?sort=employee_code"))["data"]
    assert [p["employee_code"] for p in people] == ["EMP-0001", "L-1", "W-1"]
    worker = (await call(acme.owner, "GET", f"/employees/{people[2]['id']}"))["data"]
    assert worker["job"]["manager"]["employee_code"] == "L-1"
    assert (worker["job"]["reason"], worker["nid"]) == ("hire", "•••• 7890")
    entries = await audited(acme.owner, "hrm.employee.create")
    assert len(entries) == 3
    assert entries[0]["changes"]["import_id"]["after"] == data["id"]
    async with session_factory() as session:
        events = await session.scalar(
            select(func.count()).where(OutboxEvent.type == "hrm.employee.created")
        )
        stored = await session.scalar(
            select(EmployeeImport.result).where(EmployeeImport.id == UUID(data["id"]))
        )
    assert events == 3
    # No personal number, and no name.
    assert NID not in str(stored)
    assert "Lost" not in str(stored)

    again = await call(officer, "POST", f"{path}/start")
    assert again["code"] == "IMPORT_CLOSED"
    assert (await call(officer, "POST", f"{path}/check"))["code"] == "IMPORT_CLOSED"
    ids = str(acme.owner.tenant_id), data["id"], str(officer.user_id)
    assert await import_employees({}, *ids) == 0
    assert await count_employees(acme.owner) == 3


async def test_the_file_with_errors_comes_back_corrected(
    upload, call, client, officer, acme, audited
):
    made = (await upload())["data"]
    path = f"/api/v1/hrm/imports/{made['id']}/errors"
    answer = await client.get(path, headers=officer.headers)
    sheet = load_workbook(io.BytesIO(answer.content)).active
    headings, first, second = sheet.iter_rows(values_only=True)
    assert headings[-1] == "Errors"
    assert "First name: Required" in first[-1]
    assert second[-1] == "Manager: No employee has this code"
    assert first[headings.index("NID")] == "99"
    assert len(await audited(acme.owner, "hrm.import.download_errors")) == 1
    # Another officer did not write these numbers, and may not see any.
    stranger = await acme.member("hr_officer")
    refused = await client.get(path, headers=stranger.headers)
    assert refused.json()["code"] == "FORBIDDEN"
    manager = await acme.member("hr_manager")
    assert (await client.get(path, headers=manager.headers)).status_code == 200

    book = Workbook()
    book.active.append(headings)
    book.active.append(["Found", *first[1:9], NID, *first[10:]])
    file = io.BytesIO()
    book.save(file)
    fixed = (await upload(content=file.getvalue()))["data"]
    assert (fixed["valid_rows"], fixed["error_rows"]) == (1, 0)


async def test_numbers_of_existing_employees_are_duplicates(
    upload, acme, call, officer
):
    await acme.hire("Old", nid=NID, work_email="old@example.com")
    row = line("New", "EMP-0001", nid=NID, email="Old@example.com")
    made = (await upload([row]))["data"]
    assert not made["can_start"]
    rows = (await call(officer, "GET", f"/imports/{made['id']}/rows"))["data"]
    assert {m["column"] for m in rows[0]["messages"]} == {
        "employee_code",
        "nid",
        "work_email",
    }
    answer = await call(officer, "POST", f"/imports/{made['id']}/start")
    assert answer["code"] == "NOTHING_TO_IMPORT"


async def test_codes_of_the_file_are_not_given_away(upload, call, officer, acme):
    made = (await upload([line("Auto"), line("Named", "emp-0001")]))["data"]
    await call(officer, "POST", f"/imports/{made['id']}/start")
    people = (await call(acme.owner, "GET", "/employees?sort=name"))["data"]
    assert [p["employee_code"] for p in people] == ["EMP-0002", "emp-0001"]


@pytest.mark.parametrize(
    ("content", "code"),
    [
        (b"%PDF-1.4", "INVALID_IMPORT_FILE"),
        (b"PK\x03\x04", "INVALID_IMPORT_FILE"),
        (b"Salary,Branch\n1,2\n", "IMPORT_COLUMNS"),
        (b"First name\n", "NOTHING_TO_IMPORT"),
    ],
)
async def test_other_files_are_refused(upload, files, content, code):
    assert (await upload(content=content, name="a.csv"))["code"] == code
    assert files == {}


async def test_limits(upload, monkeypatch, files):
    monkeypatch.setattr(settings, "IMPORT_MAX_ROWS", 4)
    assert (await upload())["code"] == "IMPORT_TOO_MANY_ROWS"
    monkeypatch.setattr(settings, "IMPORT_MAX_BYTES", 10)
    assert (await upload())["code"] == "IMPORT_FILE_TOO_LARGE"
    assert files == {}


async def test_an_old_check_has_to_be_repeated(upload, run, call, officer, acme):
    made = (await upload())["data"]
    path = f"/imports/{made['id']}"
    old = utcnow() - timedelta(minutes=31)
    await change(acme.owner, update(EmployeeImport).values(checked_at=old))
    assert not (await call(officer, "GET", path))["data"]["can_start"]
    answer = await call(officer, "POST", f"{path}/start")
    assert answer["code"] == "IMPORT_CHECK_OLD"
    assert (await call(officer, "POST", f"{path}/check"))["data"]["can_start"]
    assert (await run(made))["status"] == "done"


async def test_a_changed_file_is_not_imported(upload, run, acme, files, told, audited):
    made = (await upload())["data"]
    key = next(iter(files))
    files[key] += b" "
    failed = await run(made)
    assert (failed["status"], failed["problem"]) == ("failed", "IMPORT_FILE_CHANGED")
    assert told[-1]["status"] == "failed"
    assert await count_employees(acme.owner) == 0
    assert len(await audited(acme.owner, "hrm.import.failed")) == 1


async def test_what_changed_since_the_check_stops_it(upload, run, call, officer, acme):
    made = (await upload())["data"]
    await acme.hire("Quick", work_email="worker@example.com")
    path = f"/imports/{made['id']}"
    assert (await run(made))["problem"] == "IMPORT_ROWS_CHANGED"
    assert await count_employees(acme.owner) == 1
    # A new check shows what it is.
    assert (await call(officer, "POST", f"{path}/check"))["data"]["valid_rows"] == 2


async def test_all_rows_or_none(upload, run, acme, monkeypatch):
    made = (await upload())["data"]
    add, calls = EmployeeService.add, []

    async def fail_at_the_third(self, *args, **options):
        calls.append(1)
        if len(calls) == 3:
            raise RuntimeError
        return await add(self, *args, **options)

    monkeypatch.setattr(EmployeeService, "add", fail_at_the_third)
    failed = await run(made)
    assert (failed["status"], failed["problem"]) == ("failed", "INTERNAL_ERROR")
    assert await count_employees(acme.owner) == 0
    # The next free code was not used up either.
    monkeypatch.setattr(EmployeeService, "add", add)
    assert (await run(made))["status"] == "done"


async def test_files_are_deleted_after_some_days(
    upload, call, officer, acme, files, audited, client
):
    old, new = (await upload())["data"], (await upload())["data"]
    long_ago = utcnow() - timedelta(days=31)
    await change(
        acme.owner,
        update(EmployeeImport)
        .where(EmployeeImport.id == UUID(old["id"]))
        .values(created_at=long_ago),
    )
    assert await clean_employee_imports({}) == 1
    assert await clean_employee_imports({}) == 0
    assert len(files) == 1
    assert len(await audited(acme.owner, "hrm.import.delete_file")) == 1
    path = f"/imports/{old['id']}"
    assert not (await call(officer, "GET", path))["data"]["has_file"]
    assert (await call(officer, "POST", f"{path}/start"))["code"] == "IMPORT_FILE_GONE"
    assert (await call(officer, "GET", f"{path}/errors"))["code"] == "IMPORT_FILE_GONE"
    listed = (await call(officer, "GET", "/imports"))["data"]
    assert [i["id"] for i in listed] == [new["id"], old["id"]]


async def test_an_import_of_a_dead_worker_is_closed(upload, call, officer, acme):
    made = (await upload())["data"]
    await change(
        acme.owner,
        update(EmployeeImport).values(
            status="importing", started_at=utcnow() - timedelta(hours=2)
        ),
    )
    await clean_employee_imports({})
    row = (await call(officer, "GET", f"/imports/{made['id']}"))["data"]
    assert (row["status"], row["problem"]) == ("failed", "INTERNAL_ERROR")


async def test_who_may_import(upload, call, acme, other):
    employee = await acme.member("employee")
    assert (await upload(by=employee))["code"] == "FORBIDDEN"
    made = (await upload())["data"]
    for path in ("", "/rows"):
        answer = await call(other.owner, "GET", f"/imports/{made['id']}{path}")
        assert answer["code"] == "NOT_FOUND"
    answer = await call(other.owner, "POST", f"/imports/{made['id']}/start")
    assert answer["code"] == "NOT_FOUND"
    async with session_factory() as session:
        await set_tenant(session, other.owner.tenant_id)
        rows = await session.execute(text("SELECT 1 FROM employee_imports"))
        assert rows.first() is None
