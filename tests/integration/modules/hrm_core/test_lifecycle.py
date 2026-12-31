from datetime import date, timedelta
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text, update

from app.core.database import session_factory
from app.core.events import EventEnvelope, OutboxEvent
from app.core.tenancy import set_tenant
from app.core.timezone import add_months, today
from app.jobs.hrm_jobs import apply_lifecycle_actions, remind_due_lifecycle
from app.modules.hrm_core.handlers import close_action
from app.modules.hrm_core.models.employee_model import Employee

TODAY = today()
SOON = TODAY + timedelta(days=20)


async def deliver() -> list[EventEnvelope]:
    """What the relay, RabbitMQ and the consumer do. Each event comes twice."""
    async with session_factory() as session:
        rows = await session.scalars(
            select(OutboxEvent)
            .where(OutboxEvent.type.startswith("approvals."))
            .order_by(OutboxEvent.id)
        )
        events = [
            EventEnvelope(
                id=row.id,
                type=row.type,
                tenant_id=row.tenant_id,
                occurred_at=row.created_at,
                payload=row.payload,
            )
            for row in rows
        ]
    for event in events * 2:
        async with session_factory() as session:
            await close_action(session, event)
    return events


async def change_rows(owner, statement) -> None:
    async with session_factory() as session:
        await set_tenant(session, owner.tenant_id)
        await session.execute(statement)
        await session.commit()


async def inbox(client, member) -> list[str]:
    response = await client.get("/api/v1/notifications", headers=member.headers)
    return [row["type"] for row in response.json()["data"]]


@pytest.fixture
async def staff(acme):
    """The lead of a worker, an HR manager and an HR officer."""

    team = SimpleNamespace(
        lead=await acme.member("employee"),
        worker=await acme.member("employee"),
        hr=await acme.member("hr_manager"),
        officer=await acme.member("hr_officer"),
    )
    boss = await acme.hire("Lead", user_id=str(team.lead.user_id))
    team.boss_id = boss["id"]
    return team


@pytest.fixture
async def person(acme, staff):
    return await acme.hire(
        "Worker",
        user_id=str(staff.worker.user_id),
        status="probation",
        join_date=str(TODAY - timedelta(days=100)),
        job={"manager_employee_id": staff.boss_id},
    )


@pytest.fixture
async def senior(call, acme):
    made = await call(acme.owner, "POST", "/designations", {"name": "Senior"})
    return made["data"]["id"]


@pytest.fixture
def ask(call, staff, person):
    async def ask(type: str, changes=None, by=None, start=TODAY, employee=None, **more):
        return await call(
            by or staff.officer,
            "POST",
            f"/employees/{(employee or person)['id']}/lifecycle",
            {
                "type": type,
                "effective_from": str(start),
                "changes": changes or {},
                "reason": "Good work",
            }
            | more,
        )

    return ask


@pytest.fixture
def decide(client):
    async def decide(*members, approve=True) -> None:
        for member in members:
            base = "/api/v1/approvals/tasks"
            waiting = await client.get(base, headers=member.headers)
            task = waiting.json()["data"][0]["id"]
            answer = await client.post(
                f"{base}/{task}/decide",
                json={"approve": approve, "comment": "Noted"},
                headers=member.headers,
            )
            assert answer.json()["success"], answer.json()
        await deliver()

    return decide


@pytest.fixture
def show(call, acme, person):
    async def show(what: str = "") -> dict | list:
        path = f"/employees/{person['id']}{what}"
        return (await call(acme.owner, "GET", path))["data"]

    return show


class TestFlow:
    async def test_a_promotion_from_request_to_job_history(
        self, ask, staff, decide, show, senior, audited, acme
    ):
        made = await ask("promotion", {"designation_id": senior})
        assert made["data"]["status"] == "pending_approval"
        assert made["data"]["changes"] == [
            {
                "key": "designation",
                "kind": "text",
                "before": "Engineering",
                "value": "Senior",
            }
        ]
        assert (await show())["job"]["designation"]["name"] == "Engineering"
        await decide(staff.lead, staff.hr)

        action = (await show("/lifecycle"))[0]
        assert (action["status"], action["can_cancel"]) == ("applied", False)
        history = await show("/job-history")
        assert [row["reason"] for row in history] == ["promotion", "hire"]
        assert history[0]["designation"]["name"] == "Senior"
        assert history[0]["note"] == "Good work"
        entries = await audited(acme.owner, "hrm.lifecycle.apply")
        assert len(entries) == 1
        assert entries[0]["changes"]["designation"]["after"] == "Senior"
        async with session_factory() as session:
            payloads = list(
                await session.scalars(
                    select(OutboxEvent.payload).where(
                        OutboxEvent.type == "hrm.lifecycle.applied"
                    )
                )
            )
        assert [p.keys() for p in payloads] == [
            {"employee_id", "action_id", "type", "job_id"}
        ]

    async def test_a_later_day_waits_for_the_job(
        self, ask, staff, decide, show, senior, monkeypatch
    ):
        await ask("promotion", {"designation_id": senior}, start=SOON)
        await decide(staff.lead, staff.hr)
        assert (await show("/lifecycle"))[0]["status"] == "approved"
        assert await apply_lifecycle_actions({}) == 0
        monkeypatch.setattr(
            "app.modules.hrm_core.services.lifecycle_service.today", lambda: SOON
        )
        assert await apply_lifecycle_actions({}) == 1
        assert await apply_lifecycle_actions({}) == 0
        assert len(await show("/job-history")) == 2

    async def test_a_rejection_changes_nothing(self, ask, staff, decide, show, senior):
        await ask("promotion", {"designation_id": senior})
        await decide(staff.lead, approve=False)
        assert (await show("/lifecycle"))[0]["status"] == "rejected"
        assert len(await show("/job-history")) == 1

    async def test_withdrawing_the_request_closes_the_action(
        self, ask, staff, show, client, senior
    ):
        made = (await ask("promotion", {"designation_id": senior}))["data"]
        path = f"/api/v1/approvals/requests/{made['approval_request_id']}/withdraw"
        await client.post(path, headers=staff.officer.headers)
        await deliver()
        assert (await show("/lifecycle"))[0]["status"] == "cancelled"

    async def test_approvers_see_the_facts(self, ask, staff, client, senior):
        made = (await ask("promotion", {"designation_id": senior}, note="Psst"))["data"]
        path = f"/api/v1/approvals/requests/{made['approval_request_id']}"
        detail = await client.get(path, headers=staff.lead.headers)
        facts = {f["key"]: f["value"] for f in detail.json()["data"]["facts"]}
        assert facts == {
            "employee": "Worker (EMP-0002)",
            "effective_from": str(TODAY),
            "designation": "Senior",
            "reason": "Good work",
            "note": "Psst",
        }

    async def test_other_events_are_ignored(self, session):
        payload = {"subject_type": "crm.deal", "subject_id": str(uuid4())}
        for type in ("approvals.request.approved", "approvals.request.submitted"):
            event = EventEnvelope(
                id=uuid4(),
                type=type,
                tenant_id=None,
                occurred_at="2026-01-01T00:00Z",
                payload=payload,
            )
            await close_action(session, event)


class TestTypes:
    async def test_confirmation(self, ask, staff, decide, show, call, acme, person):
        body = {"employment_type": "probation", "effective_from": person["join_date"]}
        job = acme.refs | body | {"manager_employee_id": staff.boss_id}
        await call(acme.owner, "POST", f"/employees/{person['id']}/job-history", job)
        made = await ask("confirmation")
        assert made["data"]["changes"][0]["value"] == "permanent"
        await decide(staff.lead, staff.hr)
        after = await show()
        assert after["status"] == "active"
        assert after["job"]["employment_type"] == "permanent"

    async def test_a_longer_probation(self, ask, staff, decide, show, person):
        assert person["probation_end_date"] == str(
            add_months(date.fromisoformat(person["join_date"]), 6)
        )
        joined = date.fromisoformat(person["join_date"])
        too_long = {"probation_end_date": str(add_months(joined, 10))}
        refused = await ask("probation_extension", too_long)
        assert refused["errors"][0]["field"] == "changes.probation_end_date"
        end = str(add_months(joined, 8))
        await ask("probation_extension", {"probation_end_date": end})
        await decide(staff.lead, staff.hr)
        after = await show()
        assert (after["probation_end_date"], after["status"]) == (end, "probation")

    async def test_contract_and_its_renewal(self, ask, staff, decide, show):
        first, second = str(TODAY + timedelta(90)), str(TODAY + timedelta(400))
        changes = {"employment_type": "contract", "contract_end_date": first}
        await ask("employment_type_change", changes)
        await decide(staff.lead, staff.hr)
        assert (await show())["contract_end_date"] == first
        await ask("contract_renewal", {"contract_end_date": second})
        await decide(staff.lead, staff.hr)
        after = await show()
        assert after["contract_end_date"] == second
        # The same day again: one row, with the newest reason.
        assert [r["reason"] for r in await show("/job-history")] == [
            "contract_renewal",
            "hire",
        ]

    async def test_a_transfer_needs_records_that_fit(self, ask, person, staff, call):
        wrong = await ask("transfer", {"branch_id": str(uuid4())})
        assert wrong["errors"][0]["field"] == "changes.branch_id"
        loop = await ask(
            "transfer",
            {"manager_employee_id": person["id"]},
            by=staff.hr,
            employee={"id": staff.boss_id},
        )
        assert loop["errors"][0]["field"] == "changes.manager_employee_id"

    async def test_planned_rows_get_the_new_value_too(
        self, ask, staff, decide, show, call, acme, person, senior
    ):
        sales = await call(
            acme.owner, "POST", "/departments", {"name": "Sales", "code": "SAL"}
        )
        planned = acme.refs | {
            "employment_type": "permanent",
            "manager_employee_id": staff.boss_id,
            "department_id": sales["data"]["id"],
            "effective_from": str(SOON),
        }
        path = f"/employees/{person['id']}/job-history"
        assert (await call(acme.owner, "POST", path, planned))["success"]
        await ask("promotion", {"designation_id": senior})
        await decide(staff.lead, staff.hr)
        rows = await show("/job-history")
        assert [(r["department"]["name"], r["designation"]["name"]) for r in rows] == [
            ("Sales", "Senior"),
            ("Engineering", "Senior"),
            ("Engineering", "Engineering"),
        ]

    async def test_before_joining_is_refused(self, ask, person, senior):
        day = date.fromisoformat(person["join_date"]) - timedelta(1)
        answer = await ask("promotion", {"designation_id": senior}, start=day)
        assert answer["errors"][0]["field"] == "effective_from"

    async def test_back_dated_is_allowed_and_marked(self, ask, senior):
        day = TODAY - timedelta(10)
        made = await ask("promotion", {"designation_id": senior}, start=day)
        assert made["data"]["is_back_dated"]


class TestRules:
    async def test_one_of_a_kind_at_a_time(self, ask, senior, acme):
        await ask("promotion", {"designation_id": senior})
        again = await ask("promotion", {"designation_id": senior})
        assert again["code"] == "LIFECYCLE_PENDING"
        other = await ask("transfer", {"manager_employee_id": None})
        assert other["success"], other

    async def test_the_document_is_theirs(self, ask, senior):
        answer = await ask(
            "promotion", {"designation_id": senior}, document_id=str(uuid4())
        )
        assert answer["errors"][0]["field"] == "document_id"

    async def test_an_employee_with_something_open_is_not_deleted(
        self, ask, senior, call, acme, person
    ):
        await ask("promotion", {"designation_id": senior})
        answer = await call(acme.owner, "DELETE", f"/employees/{person['id']}")
        assert {"field": "lifecycle", "message": "1"} in answer["errors"]

    async def test_cancelling(self, ask, staff, call, senior, acme, client, person):
        made = (await ask("promotion", {"designation_id": senior}))["data"]
        path = f"/lifecycle/{made['id']}/cancel"
        # The employee sees it, but may not cancel it.
        assert (await call(staff.worker, "POST", path))["code"] == "LIFECYCLE_CLOSED"
        assert (await call(staff.lead, "POST", path))["code"] == "NOT_FOUND"
        assert (await call(staff.hr, "POST", path))["success"]
        assert (await call(staff.hr, "POST", path))["code"] == "LIFECYCLE_CLOSED"
        waiting = await client.get(
            "/api/v1/approvals/tasks", headers=staff.lead.headers
        )
        assert waiting.json()["data"] == []
        # So there is room for another one.
        assert (await ask("promotion", {"designation_id": senior}))["success"]

    async def test_a_problem_on_the_day_is_told_once(
        self, ask, staff, decide, call, acme, senior, client, show, monkeypatch
    ):
        await ask("promotion", {"designation_id": senior}, start=SOON)
        await decide(staff.lead, staff.hr)
        archived = f"/designations/{senior}/archive"
        assert (await call(acme.owner, "POST", archived))["success"]
        monkeypatch.setattr(
            "app.modules.hrm_core.services.lifecycle_service.today", lambda: SOON
        )
        for _ in range(2):
            assert await apply_lifecycle_actions({}) == 0
        action = (await show("/lifecycle"))[0]
        assert (action["status"], action["problem"]) == (
            "approved",
            "INVALID_REFERENCE",
        )
        assert (await inbox(client, staff.hr)).count("hrm.lifecycle.problem") == 1


class TestWhoMay:
    async def test_employees_see_their_own_and_ask_for_nothing(
        self, ask, staff, call, person, senior
    ):
        await ask("promotion", {"designation_id": senior}, note="For HR only")
        path = f"/employees/{person['id']}/lifecycle"
        own = await call(staff.worker, "GET", path)
        assert [a["note"] for a in own["data"]] == [""]
        assert (await call(staff.worker, "GET", "/lifecycle"))["meta"]["total"] == 1
        answer = await ask("promotion", {"designation_id": senior}, by=staff.worker)
        assert answer["code"] == "FORBIDDEN"
        other = f"/employees/{staff.boss_id}/lifecycle"
        assert (await call(staff.worker, "GET", other))["code"] == "EMPLOYEE_NOT_FOUND"

    async def test_a_team_leader_asks_for_the_team_only(
        self, ask, client, acme, staff, senior
    ):
        role = {
            "name": "Team leader",
            "permissions": dict.fromkeys(
                ("hrm.lifecycle.request", "hrm.lifecycle.read"), "team"
            ),
        }
        owner = acme.owner.headers
        made = await client.post("/api/v1/roles", json=role, headers=owner)
        await client.put(
            f"/api/v1/users/{staff.lead.membership_id}/roles",
            json={"role_ids": [made.json()["data"]["id"]]},
            headers=owner,
        )
        change = {"designation_id": senior}
        assert (await ask("promotion", change, by=staff.lead))["success"]
        own = await ask(
            "promotion", change, by=staff.lead, employee={"id": staff.boss_id}
        )
        assert own["code"] == "EMPLOYEE_NOT_FOUND"

    async def test_companies_are_apart(self, ask, senior, other, call):
        made = (await ask("promotion", {"designation_id": senior}))["data"]
        assert (await call(other.owner, "GET", "/lifecycle"))["data"] == []
        answer = await call(other.owner, "POST", f"/lifecycle/{made['id']}/cancel")
        assert answer["code"] == "NOT_FOUND"
        async with session_factory() as session:
            await set_tenant(session, other.owner.tenant_id)
            for table in ("hrm_lifecycle_actions", "hrm_lifecycle_reminders"):
                rows = await session.execute(text(f"SELECT 1 FROM {table}"))
                assert rows.first() is None

    async def test_the_list_and_its_filters(self, ask, senior, call, staff, acme):
        await ask("promotion", {"designation_id": senior})
        for query, total in (
            ("?type=promotion&status=pending_approval&search=work", 1),
            (f"?department_id={acme.refs['department_id']}&sort=created_at", 1),
            (f"?department_id={uuid4()}", 0),
            ("?type=transfer", 0),
            ("?status=applied", 0),
        ):
            found = await call(staff.hr, "GET", f"/lifecycle{query}")
            assert found["meta"]["total"] == total, query


class TestDue:
    @pytest.fixture
    async def ending(self, acme, person):
        """Probation ends in seven days, a contract ended yesterday."""
        await change_rows(
            acme.owner,
            update(Employee)
            .where(Employee.id == UUID(person["id"]))
            .values(probation_end_date=TODAY + timedelta(7)),
        )
        yesterday = str(TODAY - timedelta(1))
        return await acme.hire(
            "Temp",
            contract_end_date=yesterday,
            job={"employment_type": "contract"},
        )

    async def test_the_list(self, ending, ask, call, staff):
        rows = (await call(staff.hr, "GET", "/lifecycle/due"))["data"]
        assert [(r["kind"], r["days_left"], r["is_requested"]) for r in rows] == [
            ("contract", -1, False),
            ("confirmation", 7, False),
        ]
        await ask("confirmation")
        found = await call(staff.hr, "GET", "/lifecycle/due?kind=confirmation&page=1")
        assert found["data"][0]["is_requested"]
        assert (await call(staff.worker, "GET", "/lifecycle/due"))["meta"]["total"] == 1

    async def test_reminders_once_each(self, ending, staff, client):
        assert await remind_due_lifecycle({}) == 2
        assert await remind_due_lifecycle({}) == 0
        assert sorted(await inbox(client, staff.hr)) == [
            "hrm.confirmation.due",
            "hrm.contract.due",
        ]
        assert await inbox(client, staff.lead) == ["hrm.confirmation.due"]
        # Not to whom it is about.
        assert await inbox(client, staff.worker) == []

    async def test_a_new_date_gets_new_reminders(self, ending, acme, person):
        await remind_due_lifecycle({})
        await change_rows(
            acme.owner,
            update(Employee)
            .where(Employee.id == UUID(person["id"]))
            .values(probation_end_date=TODAY + timedelta(6)),
        )
        assert await remind_due_lifecycle({}) == 1

    async def test_probation_follows_the_joining_date(self, call, acme, person, show):
        path = f"/employees/{person['id']}"
        joined = TODAY - timedelta(50)
        await call(acme.owner, "PATCH", path, {"join_date": str(joined)})
        assert (await show())["probation_end_date"] == str(add_months(joined, 6))
        # Somebody active from the start has no probation.
        other = await acme.hire("Active")
        assert other["probation_end_date"] is None
