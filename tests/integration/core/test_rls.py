"""Tenant A must never reach tenant B: not through the app, and not through raw SQL."""

from uuid import uuid7

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core.base_model import Base
from app.core.database import transaction
from app.core.tenancy import TenantMixin, set_identity, set_tenant
from app.modules.notifications.models.notification_model import Notification
from app.modules.notifications.repositories.notification_repository import (
    NotificationRepository,
)
from app.modules.rbac.repositories.role_repository import RoleRepository
from app.modules.users.repositories.user_repository import MembershipRepository
from tests.factories import create_member, create_tenant

TENANT_TABLES = sorted(
    mapper.local_table.name
    for mapper in Base.registry.mappers
    if issubclass(mapper.class_, TenantMixin)
)
# Tables with a tenant_id that are outside RLS on purpose (ADR-004, ADR-005).
PLATFORM_TABLES = {
    "breach_logs",
    "one_time_links",
    "outbox_events",
    "platform_audit_logs",
    "refresh_tokens",
    "subscriptions",
    "tenant_modules",
}


@pytest.fixture
async def tenants():
    a, b = await create_tenant("Alpha"), await create_tenant("Beta")
    return await create_member(a), await create_member(b)


async def count(session, table: str) -> int:
    return await session.scalar(text(f"SELECT count(*) FROM {table}"))


async def test_the_app_role_cannot_bypass_rls(session):
    row = (
        await session.execute(
            text(
                "SELECT current_user, rolsuper, rolbypassrls FROM pg_roles"
                " WHERE rolname = current_user"
            )
        )
    ).one()
    assert tuple(row) == ("erp_app", False, False)
    owned = "SELECT count(*) FROM pg_tables WHERE tableowner = current_user"
    assert await session.scalar(text(owned)) == 0


async def test_every_table_with_a_tenant_is_isolated(session):
    rows = await session.execute(
        text(
            "SELECT c.relname, c.relrowsecurity AND c.relforcerowsecurity"
            " FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid"
            " JOIN pg_namespace n ON n.oid = c.relnamespace"
            " WHERE a.attname = 'tenant_id' AND c.relkind = 'r'"
            " AND n.nspname = 'public'"
        )
    )
    forced = dict(tuple(row) for row in rows)
    assert {name for name, isolated in forced.items() if isolated} == set(TENANT_TABLES)
    assert {
        name for name, isolated in forced.items() if not isolated
    } == PLATFORM_TABLES


async def test_without_a_tenant_nothing_is_visible(session, tenants):
    for table in TENANT_TABLES:
        assert await count(session, table) == 0, table


@pytest.mark.parametrize("table", TENANT_TABLES)
async def test_raw_sql_sees_only_the_current_tenant(session, tenants, table):
    a, _ = tenants
    await set_tenant(session, a.tenant_id)
    seen = await session.scalars(text(f"SELECT DISTINCT tenant_id FROM {table}"))
    assert set(seen) <= {a.tenant_id}


async def test_raw_sql_cannot_change_another_tenant(session, tenants):
    a, b = tenants
    await set_tenant(session, a.tenant_id)
    for statement in (
        "UPDATE memberships SET display_name = 'x' WHERE id = :id",
        "UPDATE roles SET name = 'x' WHERE tenant_id = :tenant",
        "DELETE FROM membership_roles WHERE tenant_id = :tenant",
    ):
        parameters = {"id": b.membership_id, "tenant": b.tenant_id}
        used = {k: v for k, v in parameters.items() if f":{k}" in statement}
        result = await session.execute(text(statement), used)
        assert result.rowcount == 0, statement


async def test_raw_sql_cannot_insert_into_another_tenant(session, tenants):
    a, b = tenants
    await set_tenant(session, a.tenant_id)
    with pytest.raises(DBAPIError, match="row-level security"):
        await session.execute(
            text(
                "INSERT INTO roles (id, tenant_id, code, name, description, is_system,"
                " requires_two_factor, created_at, updated_at)"
                " VALUES (:id, :tenant, 'x', 'x', '', false, false, now(), now())"
            ),
            {"id": uuid7(), "tenant": b.tenant_id},
        )


async def test_a_row_cannot_be_moved_to_another_tenant(session, tenants):
    a, b = tenants
    await set_tenant(session, a.tenant_id)
    with pytest.raises(DBAPIError, match="row-level security"):
        await session.execute(
            text("UPDATE memberships SET tenant_id = :b"), {"b": b.tenant_id}
        )


async def test_references_cannot_cross_tenants(session, tenants):
    """Foreign key checks ignore RLS, so the keys themselves include the tenant."""
    a, b = tenants
    await set_tenant(session, b.tenant_id)
    role_of_b = (await RoleRepository(session).list_all())[0]
    await set_tenant(session, a.tenant_id)
    with pytest.raises(IntegrityError, match="foreign key"):
        await session.execute(
            text(
                "INSERT INTO membership_roles (id, tenant_id, membership_id, role_id,"
                " created_at, updated_at)"
                " VALUES (:id, :tenant, :membership, :role, now(), now())"
            ),
            {
                "id": uuid7(),
                "tenant": a.tenant_id,
                "membership": a.membership_id,
                "role": role_of_b.id,
            },
        )


async def test_repositories_see_only_the_current_tenant(session, tenants):
    a, b = tenants
    await set_tenant(session, a.tenant_id)
    memberships = MembershipRepository(session)
    assert [m.id for m in await memberships.all()] == [a.membership_id]
    assert await memberships.get(b.membership_id) is None


async def test_repositories_filter_even_if_rls_did_not(session, tenants):
    a, _ = tenants
    await set_tenant(session, a.tenant_id)
    statement = str(MembershipRepository(session).query())
    assert "memberships.tenant_id = :tenant_id_1" in statement


async def test_repositories_refuse_to_work_without_a_tenant(session):
    with pytest.raises(RuntimeError, match="No tenant"):
        await MembershipRepository(session).all()


async def test_repositories_refuse_an_entity_of_another_tenant(session, tenants):
    a, b = tenants
    await set_tenant(session, a.tenant_id)
    entity = Notification(
        tenant_id=b.tenant_id, user_id=a.user_id, type="x", title="x", data={}
    )
    with pytest.raises(RuntimeError, match="another tenant"):
        await NotificationRepository(session).add(entity)


async def test_the_tenant_is_set_again_in_every_transaction(session, tenants):
    a, _ = tenants
    await set_tenant(session, a.tenant_id)
    for _ in range(2):
        async with transaction(session):
            assert await count(session, "memberships") == 1


async def test_people_see_their_own_memberships_in_all_tenants(session, tenants):
    a, b = tenants
    await set_identity(session, a.user_id)
    memberships = MembershipRepository(session)
    assert [m.id for m in await memberships.list_of_user(a.user_id)] == [
        a.membership_id
    ]
    assert await memberships.list_of_user(b.user_id) == []
    # The extra policy is for reading only.
    changed = await session.execute(text("UPDATE memberships SET display_name = 'x'"))
    assert changed.rowcount == 0


@pytest.mark.parametrize("table", ["audit_logs", "platform_audit_logs"])
@pytest.mark.parametrize("statement", ["DELETE FROM {}", "UPDATE {} SET action = 'x'"])
async def test_the_audit_log_is_append_only(session, table, statement):
    with pytest.raises(DBAPIError, match="permission denied"):
        await session.execute(text(statement.format(table)))
