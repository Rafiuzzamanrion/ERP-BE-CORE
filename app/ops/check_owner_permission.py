"""Report custom roles that hold what only the owner of a company may have (ADR-020).

    uv run python -m app.ops.check_owner_permission

Changes nothing. Ends with code 1 if it finds any. To repair one, open the role in the
web app, take the permission away and save it.
"""

import asyncio
import sys

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.base_model import import_all_models
from app.core.database import init_database, session_factory
from app.core.lifespan import close_connections
from app.core.tenancy import set_tenant
from app.modules.rbac.constants import OWNER_ONLY
from app.modules.rbac.services.rbac_service import RbacService
from app.modules.tenants.services.tenant_service import TenantService


async def run(session: AsyncSession) -> list[str]:
    lines = []
    for tenant_id in await TenantService(session).all_ids():
        await set_tenant(session, tenant_id)
        for role in await RbacService(session).custom_owner_roles():
            codes = ", ".join(sorted(OWNER_ONLY & role.permissions.keys()))
            lines.append(
                f"Company {tenant_id}: role {role.name!r} ({role.id}): {codes}"
            )
    return lines


async def main() -> int:
    import_all_models()
    init_database()
    async with session_factory() as session:
        lines = await run(session)
    await close_connections()
    print("\n".join(lines) or "No custom role holds an owner-only permission.")
    return 1 if lines else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
