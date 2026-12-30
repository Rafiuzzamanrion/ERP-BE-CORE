from datetime import date, timedelta

import pytest

from app.core.timezone import today

TODAY = today()
SOON, LATER = str(TODAY + timedelta(days=30)), str(TODAY + timedelta(days=60))


@pytest.fixture
async def person(acme):
    return await acme.hire()


@pytest.fixture
def change(call, acme):
    async def change(employee: dict, start: str, **job) -> dict:
        body = {"employment_type": "permanent", "effective_from": start}
        path = f"/employees/{employee['id']}/job-history"
        return await call(acme.owner, "POST", path, acme.refs | body | job)

    return change


@pytest.fixture
async def sales(call, acme):
    body = {"name": "Sales", "code": "SAL"}
    return (await call(acme.owner, "POST", "/departments", body))["data"]["id"]


async def rows(call, acme, person) -> list[tuple]:
    path = f"/employees/{person['id']}/job-history"
    return [
        (
            r["effective_from"],
            r["effective_to"],
            r["department"]["name"],
            r["reason"],
            r["state"],
        )
        for r in (await call(acme.owner, "GET", path))["data"]
    ]


async def test_a_planned_change_waits_for_its_day(
    call, acme, person, change, sales, session
):
    from sqlalchemy import text

    assert (await change(person, SOON, department_id=sales, note="New team"))["success"]
    day_before = str(date.fromisoformat(SOON) - timedelta(days=1))
    assert await rows(call, acme, person) == [
        (SOON, None, "Sales", "change", "planned"),
        ("2026-01-01", day_before, "Engineering", "hire", "current"),
    ]
    shown = (await call(acme.owner, "GET", f"/employees/{person['id']}"))["data"]
    assert shown["job"]["department"]["name"] == "Engineering"
    event = "SELECT payload FROM outbox_events WHERE type = 'hrm.employee.job_changed'"
    payload = await session.scalar(text(event))
    assert payload["employee_id"] == person["id"]
    assert payload["fields"] == ["department_id"]


async def test_a_correction_in_the_past_keeps_what_came_after(
    call, acme, person, change, sales
):
    await change(person, SOON, department_id=sales)
    await change(person, "2026-02-01", department_id=sales)
    found = await rows(call, acme, person)
    assert [r[0] for r in found] == [SOON, "2026-02-01", "2026-01-01"]
    assert found[1][3:] == ("correction", "current")
    assert found[2][1:] == ("2026-01-31", "Engineering", "hire", "past")


async def test_a_correction_from_the_first_day_replaces_the_row(
    call, acme, person, change, sales, audited
):
    assert (await change(person, "2026-01-01", department_id=sales))["success"]
    assert await rows(call, acme, person) == [
        ("2026-01-01", None, "Sales", "hire", "current")
    ]
    entry = (await audited(acme.owner, "hrm.employee.job.correct"))[0]
    assert "department" in entry["changes"]


async def test_nothing_starts_before_joining(person, change):
    answer = await change(person, "2025-12-31")
    assert (answer["code"], answer["errors"][0]["field"]) == (
        "INVALID_JOB_DATE",
        "effective_from",
    )


async def test_a_planned_change_can_be_cancelled(call, acme, person, change, sales):
    made = await change(person, SOON, department_id=sales)
    path = f"/employees/{person['id']}/job-history"
    assert (await call(acme.owner, "DELETE", f"{path}/{made['data']['id']}"))["success"]
    assert await rows(call, acme, person) == [
        ("2026-01-01", None, "Engineering", "hire", "current")
    ]
    first = (await call(acme.owner, "GET", path))["data"][0]["id"]
    assert (await call(acme.owner, "DELETE", f"{path}/{first}"))[
        "code"
    ] == "JOB_NOT_PLANNED"


async def test_reporting_lines_never_go_round(acme, person, change):
    dev = await acme.hire("Dev", job={"manager_employee_id": person["id"]})
    for manager in (dev, person):
        answer = await change(person, SOON, manager_employee_id=manager["id"])
        assert (answer["code"], answer["errors"][0]["field"]) == (
            "REPORTING_LOOP",
            "manager_employee_id",
        )
    # Once Dev has moved away, the line is free.
    assert (await change(dev, SOON))["success"]
    assert (await change(person, LATER, manager_employee_id=dev["id"]))["success"]


async def test_the_branch_belongs_to_the_legal_entity(call, acme, person, change):
    made = await call(acme.owner, "POST", "/legal-entities", {"name": "Beta"})
    answer = await change(person, SOON, legal_entity_id=made["data"]["id"])
    assert (answer["code"], answer["errors"][0]["field"]) == (
        "INVALID_REFERENCE",
        "branch_id",
    )


async def test_only_those_who_may_edit(call, acme, person):
    payroll = await acme.member("payroll_officer")
    path = f"/employees/{person['id']}/job-history"
    body = acme.refs | {"employment_type": "permanent", "effective_from": SOON}
    assert (await call(payroll, "POST", path, body))["code"] == "FORBIDDEN"
    assert (await call(payroll, "GET", path))["success"]
