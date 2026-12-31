from dataclasses import dataclass, field
from uuid import UUID, uuid4

import pytest

from app.core.context import RequestContext, set_context
from app.core.database import session_factory
from app.core.tenancy import set_tenant
from app.modules.approvals import registry
from app.modules.approvals.constants import ApproverKind
from app.modules.approvals.registry import DefaultStep, Fact, SubjectType
from app.modules.approvals.services.approval_service import ApprovalService
from tests.factories import Member
from tests.integration.modules.hrm_core.conftest import (  # noqa: F401
    Company,
    acme,
    audited,
    call,
    files,
    other,
)

EXPENSE = "test.expense"


async def facts(_session, subject_id: UUID) -> list[Fact]:
    return [Fact("note", str(subject_id), before="nothing")]


@pytest.fixture(autouse=True)
def expense(monkeypatch) -> None:
    """A subject that no real module has. Companies made afterwards know it."""
    monkeypatch.setitem(
        registry._subject_types,
        EXPENSE,
        SubjectType(
            code=EXPENSE,
            name="Expense",
            module="hrm",
            reader_permission="hrm.org.manage",
            facts=facts,
            default_steps=(
                DefaultStep(ApproverKind.LINE_MANAGER, level=1),
                DefaultStep(ApproverKind.ROLE, role="hr_manager"),
            ),
        ),
    )


@pytest.fixture
def api(client):
    async def api(member: Member, method: str, path: str, json=None, **options):
        response = await client.request(
            method,
            f"/api/v1/approvals{path}",
            json=json,
            headers=member.headers,
            **options,
        )
        return response.json()

    return api


@dataclass
class Team:
    """Boss leads Lead, who leads Worker. Everybody has an account."""

    company: Company
    api: object
    boss: Member
    lead: Member
    worker: Member
    hr: Member
    officer: Member
    employees: dict[str, str] = field(default_factory=dict)

    @property
    def owner(self) -> Member:
        return self.company.owner

    async def submit(
        self, by: Member | None = None, about: str = "worker", **context
    ) -> str:
        async with session_factory() as session:
            await set_tenant(session, self.owner.tenant_id)
            by = by or self.officer
            set_context(RequestContext(request_id="test", actor_id=by.user_id))
            person = await registry.find_person(session, UUID(self.employees[about]))
            values = vars(person.context) | context
            request = await ApprovalService(session).submit(
                EXPENSE, uuid4(), registry.Context(**values), "Taxi of Worker"
            )
        return str(request.id)

    async def waiting(self, member: Member) -> list[dict]:
        return (await self.api(member, "GET", "/tasks"))["data"]

    async def decide(self, member: Member, *, approve=True, comment="") -> dict:
        task = (await self.waiting(member))[0]
        return await self.api(
            member,
            "POST",
            f"/tasks/{task['id']}/decide",
            {"approve": approve, "comment": comment},
        )

    async def detail(self, member: Member, request_id: str) -> dict:
        return (await self.api(member, "GET", f"/requests/{request_id}"))["data"]

    async def default(self) -> dict:
        rows = (await self.api(self.owner, "GET", "/workflows"))["data"]
        return next(r for r in rows if r["subject_type"] == EXPENSE and r["is_default"])


@pytest.fixture
async def team(expense, acme, api) -> Team:  # noqa: F811
    boss, lead, worker = [await acme.member("employee") for _ in range(3)]
    hr, officer = await acme.member("hr_manager"), await acme.member("hr_officer")
    ids = {}
    above = None
    for name, member in (("boss", boss), ("lead", lead), ("worker", worker)):
        person = await acme.hire(
            name.title(),
            user_id=str(member.user_id),
            job={"manager_employee_id": above},
        )
        above = ids[name] = person["id"]
    return Team(acme, api, boss, lead, worker, hr, officer, ids)
