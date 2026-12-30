"""The sample company of local development."""

import pytest
from sqlalchemy import text

from app.core.tenancy import set_tenant
from app.modules.hrm_core.constants import OrgKind
from app.modules.hrm_core.schemas.organization_schema import OrgQuery
from app.modules.hrm_core.services.organization_service import OrganizationService
from app.modules.hrm_core.services.reporting_service import ReportingService
from app.modules.tenants.services.tenant_service import TenantService
from app.seeds.dev_accounts import seed_dev_accounts
from app.seeds.dev_hrm import seed_dev_hrm


@pytest.fixture(autouse=True)
def files(monkeypatch) -> dict[str, bytes]:
    stored: dict[str, bytes] = {}

    async def upload(key: str, content: bytes, _content_type: str) -> None:
        stored[key] = content

    async def nothing() -> None:
        return None

    monkeypatch.setattr("app.integrations.storage.b2.upload_file", upload)
    monkeypatch.setattr("app.integrations.storage.b2.create_bucket", nothing)
    return stored


async def seed(session) -> None:
    await seed_dev_accounts(session)
    await seed_dev_hrm(session)


async def company(session, name: str):
    return await session.scalar(
        text("SELECT id FROM tenants WHERE name = :name"), {"name": name}
    )


async def test_the_sample_company(session, files):
    for _ in range(2):
        await seed(session)
    await set_tenant(session, await company(session, "Dev Company"))

    async def count(kind: OrgKind) -> int:
        return (await OrganizationService(session).list_page(kind, OrgQuery()))[1]

    assert {kind.value: await count(kind) for kind in OrgKind} == {
        "legal_entity": 1,
        "branch": 2,
        "department": 6,
        "designation": 10,
        "grade": 5,
        "cost_centre": 2,
    }
    people = await ReportingService(session).org_chart()
    assert len(people) == 25
    assert [p.name for p in people if p.manager_id is None] == ["Dev Owner"]

    linked = await session.scalars(
        text(
            "SELECT u.email FROM employees e JOIN users u ON u.id = e.user_id"
            " ORDER BY u.email"
        )
    )
    assert linked.all() == [
        "employee@dev.example.com",
        "hr@dev.example.com",
        "officer@dev.example.com",
        "owner@dev.example.com",
    ]


async def test_the_sample_documents_show_every_badge(session, files):
    await seed(session)
    await set_tenant(session, await company(session, "Dev Company"))
    days = (
        await session.scalars(
            text(
                "SELECT expires_on - (now() AT TIME ZONE 'Asia/Dhaka')::date"
                " FROM employee_documents WHERE expires_on IS NOT NULL"
            )
        )
    ).all()
    assert min(days) < 0
    assert any(0 <= left <= 7 for left in days)
    assert max(days) > 30
    assert all(content.startswith(b"%PDF-") for content in files.values())


async def test_only_the_first_company_has_hrm(session):
    await seed(session)
    tenants = TenantService(session)
    first, second = [
        await company(session, name) for name in ("Dev Company", "Second Company")
    ]
    assert "hrm" in await tenants.active_modules(first)
    assert "hrm" not in await tenants.active_modules(second)
