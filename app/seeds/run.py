"""Fill in system data: `uv run python -m app.seeds.run [--dev]`.

Safe to run again at any time, and after every deployment. `--dev` also creates the
local test accounts and a sample company, and is refused when deployed.
"""

import asyncio
import sys

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.base_model import import_all_models
from app.core.config import settings
from app.core.database import init_database, session_factory
from app.core.lifespan import close_connections
from app.modules.notifications.services.email_service import EmailService
from app.modules.rbac.services.rbac_service import RbacService
from app.modules.tenants.services.tenant_service import TenantService
from app.seeds.dev_accounts import seed_dev_accounts
from app.seeds.dev_hrm import seed_dev_hrm
from app.seeds.email_templates import EMAIL_TEMPLATES
from app.seeds.plans import PLANS
from app.startup import register_modules


async def seed(session: AsyncSession) -> None:
    await RbacService(session).sync_permissions()
    await EmailService(session).seed(EMAIL_TEMPLATES)
    tenants = TenantService(session)
    await tenants.seed_plans(PLANS)
    await tenants.sync_system_data()


async def main(*, dev: bool) -> None:
    if dev and settings.is_deployed:
        raise SystemExit("--dev is only for local development")
    import_all_models()
    register_modules()
    init_database()
    async with session_factory() as session:
        await seed(session)
        if dev:
            await seed_dev_accounts(session)
            await seed_dev_hrm(session)
    await close_connections()


if __name__ == "__main__":
    asyncio.run(main(dev="--dev" in sys.argv[1:]))
