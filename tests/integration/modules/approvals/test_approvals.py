from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text, update

from app.core.context import RequestContext, set_context
from app.core.database import session_factory
from app.core.events import OutboxEvent
from app.core.tenancy import set_tenant
from app.core.timezone import today
from app.jobs.approval_jobs import chase_approvals
from app.modules.approvals import registry
from app.modules.approvals.exceptions import (
    ApprovalPendingError,
    NoApproverError,
    NoWorkflowError,
)
from app.modules.approvals.models.approval_model import (
    ApprovalRequest,
    ApprovalTask,
    ApprovalWorkflow,
)
from app.modules.approvals.services.approval_service import ApprovalService
from app.modules.tenants.services.tenant_service import TenantService
from tests.factories import create_member, create_tenant
from tests.integration.modules.approvals.conftest import EXPENSE
from tests.integration.modules.hrm_core.conftest import start


async def events() -> list[str]:
    async with session_factory() as session:
        rows = await session.scalars(
            select(OutboxEvent)
            .where(OutboxEvent.type.startswith("approvals."))
            .order_by(OutboxEvent.id)
        )
        found = list(rows)
    for event in found:
        assert event.payload.keys() == {"request_id", "subject_type", "subject_id"}
    return [event.type.removeprefix("approvals.request.") for event in found]


async def inbox(client, member) -> list[str]:
    response = await client.get("/api/v1/notifications", headers=member.headers)
    return [row["type"] for row in response.json()["data"]]


async def age(team, hours: float) -> None:
    """The fake clock: every task becomes that much older."""
    async with session_factory() as session:
        await set_tenant(session, team.owner.tenant_id)
        await session.execute(
            update(ApprovalTask).values(
                created_at=ApprovalTask.created_at - timedelta(hours=hours)
            )
        )
        await session.commit()


class TestFlow:
    async def test_two_steps_to_an_approval(self, team, client, audited):
        request_id = await team.submit()
        assert [t["request"]["id"] for t in await team.waiting(team.lead)] == [
            request_id
        ]
        assert await team.waiting(team.hr) == []
        assert (await team.decide(team.lead, comment="Fine"))["success"]
        assert (await team.decide(team.hr))["success"]

        detail = await team.detail(team.officer, request_id)
        assert detail["status"] == "approved"
        assert [s["state"] for s in detail["steps"]] == ["done", "done"]
        assert detail["steps"][0]["decisions"][0]["comment"] == "Fine"
        assert detail["steps"][1]["role_name"] == "HR manager"
        assert detail["facts"][0]["key"] == "note"
        assert not detail["can_withdraw"]
        assert await events() == ["submitted", "approved"]
        assert await inbox(client, team.lead) == ["approvals.task.assigned"]
        assert await inbox(client, team.officer) == ["approvals.request.approved"]
        assert len(await audited(team.owner, "approvals.request.approve")) == 2

    async def test_the_count_for_the_menu(self, team):
        await team.submit()
        await team.submit()
        count = await team.api(team.lead, "GET", "/tasks/count")
        assert count["data"] == 2
        found = await team.api(team.lead, "GET", "/tasks?search=nothing")
        assert found["data"] == []

    async def test_a_rejection_needs_a_comment_and_ends_it(self, team, client):
        request_id = await team.submit()
        refused = await team.decide(team.lead, approve=False, comment="  ")
        assert refused["errors"] == [{"field": "comment", "message": "Say why"}]
        assert (await team.decide(team.lead, approve=False, comment="No"))["success"]
        detail = await team.detail(team.officer, request_id)
        assert detail["status"] == "rejected"
        assert [s["state"] for s in detail["steps"]] == ["rejected", "upcoming"]
        assert await team.waiting(team.hr) == []
        assert await events() == ["submitted", "rejected"]
        assert await inbox(client, team.officer) == ["approvals.request.rejected"]

    async def test_a_decision_is_for_good_and_only_for_the_approver(self, team):
        await team.submit()
        task = (await team.waiting(team.lead))[0]["id"]
        path, body = f"/tasks/{task}/decide", {"approve": True}
        for stranger in (team.worker, team.hr, team.owner):
            answer = await team.api(stranger, "POST", path, body)
            assert answer["code"] == "APPROVAL_NOT_FOUND"
        await team.api(team.lead, "POST", path, body)
        again = await team.api(team.lead, "POST", path, body)
        assert again["code"] == "APPROVAL_CLOSED"

    async def test_the_requester_can_withdraw_while_it_waits(self, team):
        request_id = await team.submit()
        path = f"/requests/{request_id}/withdraw"
        assert (await team.api(team.lead, "POST", path))["code"] == "APPROVAL_NOT_FOUND"
        assert (await team.detail(team.officer, request_id))["can_withdraw"]
        assert (await team.api(team.officer, "POST", path))["success"]
        assert await team.waiting(team.lead) == []
        again = await team.api(team.officer, "POST", path)
        assert again["code"] == "APPROVAL_CLOSED"
        assert await events() == ["submitted", "withdrawn"]

    async def test_the_module_can_cancel(self, team):
        request_id = await team.submit()
        async with session_factory() as session:
            await set_tenant(session, team.owner.tenant_id)
            service = ApprovalService(session)
            request = await service.requests.get(UUID(request_id))
            await service.cancel(EXPENSE, request.subject_id)
            # Nothing waits any more, so this is no error.
            await service.cancel(EXPENSE, request.subject_id)
        assert (await team.detail(team.officer, request_id))["status"] == "cancelled"
        assert await events() == ["submitted"]

    async def test_one_subject_waits_only_once(self, team):
        async with session_factory() as session:
            await set_tenant(session, team.owner.tenant_id)
            service, subject = ApprovalService(session), uuid4()

            set_context(RequestContext("t", actor_id=team.officer.user_id))
            await service.submit(EXPENSE, subject, registry.Context(), "One")
            with pytest.raises(ApprovalPendingError):
                await service.submit(EXPENSE, subject, registry.Context(), "Two")


class TestWhoDecides:
    async def test_nobody_decides_on_their_own_request(self, team):
        await team.submit(by=team.lead)
        assert await team.waiting(team.lead) == []
        assert len(await team.waiting(team.hr)) == 1

    async def test_nobody_decides_on_what_is_about_them(self, team):
        """The boss has no manager, so it goes to HR and not to the boss."""
        await team.submit(about="boss")
        assert await team.waiting(team.boss) == []
        assert len(await team.waiting(team.hr)) == 1

    async def test_without_anybody_else_the_owner_decides(self, team):
        await team.submit(by=team.hr, about="boss")
        assert len(await team.waiting(team.owner)) == 1

    async def test_no_workflow_is_an_error(self, team):
        async with session_factory() as session:
            await set_tenant(session, team.owner.tenant_id)
            await session.execute(
                update(ApprovalWorkflow).values(active=False, is_default=False)
            )
            await session.commit()
        with pytest.raises(NoWorkflowError):
            await team.submit()

    async def test_nobody_left_is_an_error(self, client, api, call):

        alone = await start("Alone", call)

        async with session_factory() as session:
            await set_tenant(session, alone.owner.tenant_id)
            set_context(RequestContext("t", actor_id=alone.owner.user_id))
            with pytest.raises(NoApproverError):
                await ApprovalService(session).submit(
                    EXPENSE, uuid4(), registry.Context(), "Mine"
                )

    async def test_all_of_a_role_must_agree(self, team):
        second = await team.company.member("hr_manager")
        default = await team.default()
        step = {"approver_kind": "role", "mode": "all"}
        step["approver_ref"] = default["steps"][1]["approver_ref"]
        body = {"name": "Both", "priority": 5, "steps": [step]}
        made = await team.api(
            team.owner, "POST", "/workflows", body | {"subject_type": EXPENSE}
        )
        assert made["success"], made
        request_id = await team.submit()
        await team.decide(team.hr)
        assert (await team.detail(team.officer, request_id))["status"] == "pending"
        await team.decide(second)
        assert (await team.detail(team.officer, request_id))["status"] == "approved"

    async def test_with_any_one_the_others_need_not(self, team):
        second = await team.company.member("hr_manager")
        request_id = await team.submit(by=team.lead, about="boss")
        await team.decide(team.hr)
        # The second step is for HR as well.
        await team.decide(second)
        detail = await team.detail(team.lead, request_id)
        assert detail["status"] == "approved"
        statuses = {d["status"] for s in detail["steps"] for d in s["decisions"]}
        assert statuses == {"approved", "skipped"}


class TestWhoSees:
    async def test_the_people_involved_and_readers(self, team, other):
        request_id = await team.submit()
        path = f"/requests/{request_id}"
        for member in (team.officer, team.lead, team.hr, team.owner):
            assert (await team.api(member, "GET", path))["success"]
        for member in (team.boss, other.owner):
            answer = await team.api(member, "GET", path)
            assert answer["code"] == "APPROVAL_NOT_FOUND"

    async def test_whom_it_is_about_sees_no_comments(self, team):
        request_id = await team.submit()
        await team.decide(team.lead, comment="Between us")
        steps = (await team.detail(team.worker, request_id))["steps"]
        assert steps[0]["decisions"][0]["comment"] == ""

    async def test_lists(self, team):
        await team.submit()
        path = "/requests?status=pending&search=taxi"
        assert len((await team.api(team.officer, "GET", path))["data"]) == 1
        assert (await team.api(team.owner, "GET", "/requests"))["data"] == []
        everything = await team.api(team.owner, "GET", "/requests?view=all")
        assert len(everything["data"]) == 1
        # Only their own, whatever they ask for.
        assert (await team.api(team.worker, "GET", "/requests?view=all"))["data"] == []

    async def test_another_company_has_no_rows(self, team, other):
        await team.submit()
        async with session_factory() as session:
            await set_tenant(session, other.owner.tenant_id)
            for table in (
                "approval_requests",
                "approval_tasks",
                "approval_settings",
                "approval_workflows",
                "approval_workflow_steps",
                "approval_delegations",
            ):
                rows = await session.execute(
                    text(f"SELECT DISTINCT tenant_id FROM {table}")
                )
                assert set(rows.scalars()) <= {other.owner.tenant_id}, table

    async def test_a_company_without_modules_has_an_empty_page(self, api):
        owner = await create_member(await create_tenant("Plain"))
        async with session_factory() as session:
            await set_tenant(session, owner.tenant_id)
            await TenantService(session).revoke_module(owner.tenant_id, "hrm")
        assert (await api(owner, "GET", "/tasks"))["data"] == []
        assert (await api(owner, "GET", "/subject-types"))["data"] == []
        assert (await api(owner, "GET", "/workflows"))["data"] == []


class TestChasing:
    async def test_one_reminder(self, team, client):
        await team.submit()
        await age(team, 23)
        assert await chase_approvals({}) == (0, 0)
        await age(team, 2)
        assert await chase_approvals({}) == (1, 0)
        assert await chase_approvals({}) == (0, 0)
        assert (await inbox(client, team.lead))[0] == "approvals.task.reminder"

    async def test_one_escalation(self, team, client):
        request_id = await team.submit()
        await age(team, 49)
        assert (await chase_approvals({}))[1] == 1
        assert await team.waiting(team.lead) == []
        assert (await team.waiting(team.hr))[0]["is_escalated"]
        assert await inbox(client, team.hr) == ["approvals.task.escalated"]
        await age(team, 100)
        assert (await chase_approvals({}))[1] == 0
        await team.decide(team.hr)
        detail = await team.detail(team.officer, request_id)
        assert [d["status"] for d in detail["steps"][0]["decisions"]] == [
            "expired",
            "approved",
        ]

    async def test_a_step_has_its_own_hours_and_person(self, team):
        default = await team.default()
        step = {
            "approver_kind": "line_manager",
            "line_level": 2,
            "escalate_after_hours": 5,
            "escalate_to": "user",
            "escalate_to_ref": str(team.lead.user_id),
        }
        body = {"name": default["name"], "steps": [step]}
        saved = await team.api(team.owner, "PUT", f"/workflows/{default['id']}", body)
        assert saved["success"], saved
        await team.submit()
        assert len(await team.waiting(team.boss)) == 1
        await age(team, 6)
        assert (await chase_approvals({}))[1] == 1
        assert len(await team.waiting(team.lead)) == 1

    async def test_it_stays_when_nobody_else_is_left(self, team):
        await team.submit(by=team.hr, about="boss")
        await age(team, 60)
        assert await chase_approvals({}) == (1, 0)
        assert len(await team.waiting(team.owner)) == 1

    async def test_one_company_does_not_stop_the_others(self, team, monkeypatch):
        await team.submit()

        async def fail(_self):
            raise RuntimeError

        monkeypatch.setattr(ApprovalService, "chase", fail)
        assert await chase_approvals({}) == (0, 0)


class TestDelegation:
    def body(self, delegate, **values) -> dict:
        return {
            "delegate_user_id": str(delegate.user_id),
            "starts_on": str(today()),
            "ends_on": str(today() + timedelta(days=3)),
        } | values

    async def test_the_delegate_decides_for_somebody(self, team):
        made = await team.api(team.lead, "POST", "/delegations", self.body(team.boss))
        assert made["data"]["is_active"]
        request_id = await team.submit()
        assert await team.waiting(team.lead) == []
        task = (await team.waiting(team.boss))[0]
        assert task["on_behalf_of"]["id"] == str(team.lead.user_id)
        await team.decide(team.boss)
        decision = (await team.detail(team.boss, request_id))["steps"][0]["decisions"]
        assert decision[0]["on_behalf_of"]["id"] == str(team.lead.user_id)
        assert len((await team.api(team.boss, "GET", "/delegations"))["data"]) == 1
        assert (await team.api(team.worker, "GET", "/delegations"))["data"] == []

    @pytest.mark.parametrize(
        ("change", "field"),
        [
            ({"ends_on": "2020-01-01", "starts_on": "2020-01-01"}, "ends_on"),
            ({"ends_on": "2020-01-01"}, "ends_on"),
            ({"delegate_user_id": str(uuid4())}, "delegate_user_id"),
            ({"subject_types": ["nothing"]}, "subject_types"),
        ],
    )
    async def test_refused(self, team, change, field):
        body = self.body(team.boss) | change
        answer = await team.api(team.lead, "POST", "/delegations", body)
        assert field in [error["field"] for error in answer["errors"]]

    async def test_not_to_oneself_nor_twice(self, team):
        own = await team.api(team.lead, "POST", "/delegations", self.body(team.lead))
        assert own["errors"][0]["field"] == "delegate_user_id"
        await team.api(team.lead, "POST", "/delegations", self.body(team.boss))
        twice = await team.api(team.lead, "POST", "/delegations", self.body(team.hr))
        assert twice["code"] == "DELEGATION_OVERLAP"

    async def test_only_administrators_do_it_for_others(self, team):
        body = self.body(team.boss, user_id=str(team.lead.user_id))
        answer = await team.api(team.worker, "POST", "/delegations", body)
        assert answer["code"] == "FORBIDDEN"
        made = await team.api(team.owner, "POST", "/delegations", body)
        path = f"/delegations/{made['data']['id']}"
        assert (await team.api(team.worker, "DELETE", path))["code"] == "NOT_FOUND"
        assert (await team.api(team.lead, "DELETE", path))["success"]

    async def test_anybody_can_find_a_colleague(self, team, other):
        found = await team.api(team.worker, "GET", "/people?search=test")
        assert found["meta"]["total"] == 6
        assert found["data"][0].keys() == {"id", "name"}


class TestWorkflows:
    async def test_only_with_the_permission(self, team):
        for member in (team.hr, team.officer, team.worker):
            answer = await team.api(member, "GET", "/workflows")
            assert answer["code"] == "FORBIDDEN"

    async def test_the_default_cannot_be_lost(self, team):
        default = await team.default()
        path = f"/workflows/{default['id']}"
        step = {"approver_kind": "line_manager"}
        for change in ({"active": False}, {"conditions": {"amount_min": 1}}):
            body = {"name": "Default", "steps": [step]} | change
            answer = await team.api(team.owner, "PUT", path, body)
            assert answer["code"] == "DEFAULT_WORKFLOW"

    async def test_steps_can_be_swapped_and_removed(self, team, audited):
        default = await team.default()
        path = f"/workflows/{default['id']}"
        role = {"approver_kind": "role"}
        role["approver_ref"] = default["steps"][1]["approver_ref"]
        line = {"approver_kind": "line_manager", "line_level": 1}
        for steps in ([role, line], [line, role, line], [line]):
            body = {"name": "Default", "steps": steps}
            saved = (await team.api(team.owner, "PUT", path, body))["data"]
            assert [s["approver_kind"] for s in saved["steps"]] == [
                s["approver_kind"] for s in steps
            ]
        # The same again is no change.
        await team.api(team.owner, "PUT", path, body)
        assert len(await audited(team.owner, "approvals.workflow.update")) == 3

    async def test_conditions_choose_the_workflow(self, team):
        body = {
            "subject_type": EXPENSE,
            "name": "Large",
            "priority": 3,
            "conditions": {"amount_min": 1000},
            "steps": [
                {"approver_kind": "user", "approver_ref": str(team.boss.user_id)}
            ],
        }
        made = await team.api(team.owner, "POST", "/workflows", body)
        assert made["data"]["steps"][0]["approver_name"] == "Test User"
        await team.submit(amount=5000)
        assert len(await team.waiting(team.boss)) == 1
        await team.submit(amount=10)
        assert len(await team.waiting(team.lead)) == 1

        test = {"subject_type": EXPENSE, "employee_id": team.employees["worker"]}
        for amount, name in ((5000, "Large"), (None, "Default")):
            answer = await team.api(
                team.owner, "POST", "/workflows/test", test | {"amount": amount}
            )
            assert answer["data"]["workflow_name"] == name
        assert answer["data"]["steps"][0]["people"] == [
            {"id": str(team.lead.user_id), "name": "Test User"}
        ]

    @pytest.mark.parametrize(
        "step",
        [
            {"approver_kind": "role"},
            {"approver_kind": "department_head", "line_level": 1},
            {"approver_kind": "line_manager", "line_level": 4},
            {"approver_kind": "line_manager", "escalate_to": "role"},
            {"approver_kind": "role", "approver_ref": str(uuid4())},
            {"approver_kind": "user", "approver_ref": str(uuid4())},
        ],
    )
    async def test_steps_that_make_no_sense(self, team, step):
        body = {"subject_type": EXPENSE, "name": "X", "steps": [step]}
        answer = await team.api(team.owner, "POST", "/workflows", body)
        assert answer["code"] == "VALIDATION_ERROR"

    async def test_names_and_types_are_checked(self, team):
        step = {"approver_kind": "department_head"}
        for change, field in (
            ({"subject_type": "nothing"}, "subject_type"),
            ({"name": "default"}, "name"),
        ):
            body = {"subject_type": EXPENSE, "name": "X", "steps": [step]} | change
            answer = await team.api(team.owner, "POST", "/workflows", body)
            assert answer["errors"][0]["field"] == field
        amounts = {"conditions": {"amount_min": 5, "amount_max": 1}}
        body = {"subject_type": EXPENSE, "name": "X", "steps": [step]} | amounts
        assert not (await team.api(team.owner, "POST", "/workflows", body))["success"]

    async def test_missing_records(self, team):
        body = {"name": "X", "steps": [{"approver_kind": "department_head"}]}
        path = f"/workflows/{uuid4()}"
        answer = await team.api(team.owner, "PUT", path, body)
        assert answer["code"] == "NOT_FOUND"
        test = {"subject_type": EXPENSE, "employee_id": str(uuid4())}
        answer = await team.api(team.owner, "POST", "/workflows/test", test)
        assert answer["errors"][0]["field"] == "employee_id"

    async def test_the_head_of_the_department(self, team, call):
        unit = team.company.refs["department_id"]
        await call(
            team.owner,
            "PUT",
            f"/departments/{unit}",
            {
                "name": "Engineering",
                "code": "ENG",
                "head_employee_id": team.employees["boss"],
            },
        )
        default = await team.default()
        body = {"name": "Default", "steps": [{"approver_kind": "department_head"}]}
        await team.api(team.owner, "PUT", f"/workflows/{default['id']}", body)
        await team.submit()
        assert len(await team.waiting(team.boss)) == 1

    async def test_settings_and_emails(self, team, outbox, audited):
        body = {
            "reminder_hours": 2,
            "escalation_hours": 200,
            "email_notifications": True,
        }
        before = (await team.api(team.owner, "GET", "/settings"))["data"]
        assert before == {
            "reminder_hours": 24,
            "escalation_hours": 48,
            "email_notifications": False,
        }
        await team.submit()
        assert outbox == []
        for _ in range(2):
            saved = await team.api(team.owner, "PUT", "/settings", body)
        assert saved["data"] == body
        assert len(await audited(team.owner, "approvals.settings.update")) == 1
        await team.submit()
        assert [message.to for message in outbox] == [team.lead.email]
        assert "Taxi of Worker" in outbox[0].subject


async def test_requests_keep_the_steps_they_started_with(team):
    request_id = await team.submit()
    default = await team.default()
    body = {"name": "Default", "steps": [{"approver_kind": "department_head"}]}
    await team.api(team.owner, "PUT", f"/workflows/{default['id']}", body)
    assert len((await team.detail(team.officer, request_id))["steps"]) == 2


async def test_a_subject_nobody_knows_any_more_still_shows(team, monkeypatch):
    request_id = await team.submit()
    monkeypatch.delitem(registry._subject_types, EXPENSE)
    detail = await team.detail(team.officer, request_id)
    assert (detail["subject_name"], detail["facts"]) == (EXPENSE, [])
    async with session_factory() as session:
        await set_tenant(session, team.owner.tenant_id)
        assert await session.get(ApprovalRequest, UUID(request_id))
