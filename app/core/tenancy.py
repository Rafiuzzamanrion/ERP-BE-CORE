"""Tenant isolation, in two independent layers.

1. BaseRepository adds `tenant_id = <current tenant>` to every query.
2. PostgreSQL row level security refuses other tenants' rows even to raw SQL. Its
   policies read `app.tenant_id`, which is set here at the start of every transaction.

Without a current tenant both layers show nothing.
"""

from uuid import UUID

from sqlalchemy import Connection, ForeignKey, ForeignKeyConstraint, event, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, Session, mapped_column

TENANT_KEY = "tenant_id"
IDENTITY_KEY = "user_id"

# The third argument makes these the same as SET LOCAL: gone when the transaction ends.
_SET_CONFIG = text(
    "SELECT set_config('app.tenant_id', :tenant, true),"
    " set_config('app.user_id', :user, true)"
)


class TenantMixin:
    """For tables that belong to a tenant. The migration must add the RLS policy."""

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="RESTRICT"), index=True
    )


def tenant_ref(
    column: str, table: str, ondelete: str = "RESTRICT"
) -> ForeignKeyConstraint:
    """Foreign key checks ignore RLS. Including the tenant keeps them inside it."""
    return ForeignKeyConstraint(
        ["tenant_id", column],
        [f"{table}.tenant_id", f"{table}.id"],
        ondelete=ondelete,
    )


class TenantSession(Session):
    """A session that tells PostgreSQL who is asking, in every transaction."""


def _config(session: Session | AsyncSession) -> dict[str, str]:
    return {
        "tenant": str(session.info.get(TENANT_KEY) or ""),
        "user": str(session.info.get(IDENTITY_KEY) or ""),
    }


@event.listens_for(TenantSession, "after_begin")
def _apply_on_begin(session: Session, _transaction, connection: Connection) -> None:
    connection.execute(_SET_CONFIG, _config(session))


async def _set(session: AsyncSession, key: str, value: UUID | None) -> None:
    if session.in_transaction():
        # Pending rows belong to the tenant that was current when they were added.
        await session.flush()
    session.info[key] = value
    if session.in_transaction():
        await session.execute(_SET_CONFIG, _config(session))


async def set_tenant(session: AsyncSession, tenant_id: UUID | None) -> None:
    await _set(session, TENANT_KEY, tenant_id)


async def set_identity(session: AsyncSession, user_id: UUID | None) -> None:
    """Let a user see their own memberships before a tenant is chosen."""
    await _set(session, IDENTITY_KEY, user_id)


def current_tenant_id(session: AsyncSession) -> UUID:
    tenant_id = session.info.get(TENANT_KEY)
    if tenant_id is None:
        raise RuntimeError("No tenant is set on this session")
    return tenant_id
