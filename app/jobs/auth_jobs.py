from uuid import UUID

from app.core.database import session_factory
from app.modules.auth.services.auth_service import AuthService
from app.modules.auth.services.two_factor_service import TwoFactorService


async def send_two_factor_code(_ctx: dict, challenge_id: str) -> None:
    async with session_factory() as session:
        await TwoFactorService(session).send_code(UUID(challenge_id))


async def send_password_reset(_ctx: dict, user_id: str) -> None:
    async with session_factory() as session:
        await AuthService(session).send_password_reset(UUID(user_id))
