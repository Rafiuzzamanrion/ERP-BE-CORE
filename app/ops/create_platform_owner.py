"""Make the first platform owner on a new server.

    uv run python -m app.ops.create_platform_owner --email a@b.com --confirm

Without --confirm it only says what it would do. A new account has no password: the
person sets one through "forgot password", so none is typed or shown here.
"""

import argparse
import asyncio

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.base_model import import_all_models
from app.core.database import init_database, session_factory, transaction
from app.core.lifespan import close_connections
from app.core.security import new_token
from app.core.types import normalize_email
from app.modules.auth.services.auth_service import AuthService
from app.modules.rbac.constants import PlatformRole
from app.modules.rbac.services.rbac_service import RbacService
from app.modules.users.services.user_service import UserService


async def run(
    session: AsyncSession, email: str, name: str | None, *, confirm: bool
) -> str:
    users = UserService(session)
    user = await users.find_by_email(email)
    if not confirm:
        action = "promote" if user else "create"
        return f"Would {action} {email} as platform owner. Add --confirm to do it."
    async with transaction(session):
        if user is None:
            # A random password that nobody knows, replaced through the emailed link.
            user = await users.create(
                email=email,
                name=name or email.partition("@")[0],
                password=new_token(),
            )
        await RbacService(session).set_platform_role(user.id, PlatformRole.OWNER)
    await AuthService(session).forgot_password(email)
    return f"{email} is now a platform owner. A link to set the password is on its way."


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--email", required=True, type=normalize_email)
    parser.add_argument("--name", help="Default: the first part of the address")
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args()
    import_all_models()
    init_database()
    async with session_factory() as session:
        print(await run(session, args.email, args.name, confirm=args.confirm))
    await close_connections()


if __name__ == "__main__":
    asyncio.run(main())
