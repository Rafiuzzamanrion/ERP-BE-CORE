from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import pytest

from tests.factories import Member, create_member, create_tenant

type Call = Callable[..., Awaitable[dict]]


@dataclass
class Company:
    """A company with HRM, and shortcuts to fill it through the API."""

    owner: Member
    call: Call
    refs: dict[str, str]

    async def member(self, role: str) -> Member:
        return await create_member(self.owner.tenant_id, role)

    async def hire(self, first_name: str = "Rahim", **values) -> dict:
        body = await self.call(
            self.owner,
            "POST",
            "/employees",
            {
                "first_name": first_name,
                "join_date": "2026-01-01",
                "status": "active",
                "job": self.refs
                | {"employment_type": "permanent"}
                | values.pop("job", {}),
                **values,
            },
        )
        assert body["success"], body
        return body["data"]


@pytest.fixture
def call(client) -> Call:
    async def call(member: Member, method: str, path: str, json=None, **options):
        response = await client.request(
            method, f"/api/v1/hrm{path}", json=json, headers=member.headers, **options
        )
        return response.json()

    return call


async def start(name: str, call: Call) -> Company:
    owner = await create_member(await create_tenant(name))
    entity = (await call(owner, "GET", "/legal-entities"))["data"][0]
    branch = (await call(owner, "GET", "/branches"))["data"][0]
    refs = {"legal_entity_id": entity["id"], "branch_id": branch["id"]}
    for path, field in (
        ("departments", "department_id"),
        ("designations", "designation_id"),
    ):
        body = {"name": "Engineering"} | (
            {"code": "ENG"} if path == "departments" else {}
        )
        made = await call(owner, "POST", f"/{path}", body)
        assert made["success"], made
        refs[field] = made["data"]["id"]
    return Company(owner, call, refs)


@pytest.fixture
async def acme(call) -> Company:
    return await start("Acme", call)


@pytest.fixture
async def other(call) -> Company:
    return await start("Other", call)


@pytest.fixture
def audited(client):
    """The entries of the audit log with this action."""

    async def read(member: Member, action: str) -> list[dict]:
        response = await client.get(
            f"/api/v1/audit-logs?action={action}", headers=member.headers
        )
        return response.json()["data"]

    return read


@pytest.fixture(autouse=True)
def files(monkeypatch) -> dict[str, bytes]:
    """The private bucket."""
    stored: dict[str, bytes] = {}

    async def upload(key: str, content: bytes, _content_type: str) -> None:
        stored[key] = content

    async def download(key: str) -> bytes:
        return stored[key]

    async def delete(key: str) -> None:
        stored.pop(key, None)

    monkeypatch.setattr("app.integrations.storage.b2.upload_file", upload)
    monkeypatch.setattr("app.integrations.storage.b2.download_file", download)
    monkeypatch.setattr("app.integrations.storage.b2.delete_file", delete)
    return stored
