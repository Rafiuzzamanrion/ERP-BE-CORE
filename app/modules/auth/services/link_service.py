from datetime import timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import transaction
from app.core.security import hash_token, new_token
from app.core.timezone import utcnow
from app.modules.auth.constants import INVITE_TTL, PASSWORD_RESET_TTL, LinkPurpose
from app.modules.auth.exceptions import InvalidLinkError
from app.modules.auth.models.auth_model import OneTimeLink
from app.modules.auth.repositories.auth_repository import OneTimeLinkRepository

_LIFETIME: dict[LinkPurpose, timedelta] = {
    LinkPurpose.INVITE: INVITE_TTL,
    LinkPurpose.PASSWORD_RESET: PASSWORD_RESET_TTL,
}
_PATH = {
    LinkPurpose.INVITE: "/accept-invite",
    LinkPurpose.PASSWORD_RESET: "/reset-password",
}


class LinkService:
    """Links that are emailed and work once. Only a hash of each is stored."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.links = OneTimeLinkRepository(session)

    async def create(
        self, purpose: LinkPurpose, user_id: UUID, tenant_id: UUID | None = None
    ) -> str:
        """Return the address to put in the email. Older links stop working."""
        token = new_token()
        async with transaction(self.session):
            await self.links.close_open(user_id, tenant_id, purpose)
            await self.links.add(
                OneTimeLink(
                    user_id=user_id,
                    tenant_id=tenant_id,
                    purpose=purpose,
                    token_hash=hash_token(token),
                    expires_at=utcnow() + _LIFETIME[purpose],
                )
            )
        # After "#", so that the token is not sent to servers or kept in their logs.
        return f"{settings.WEB_URL}{_PATH[purpose]}#token={token}"

    async def use(self, purpose: LinkPurpose, token: str) -> OneTimeLink:
        async with transaction(self.session):
            link = await self.links.lock_valid(hash_token(token), purpose)
            if link is None:
                raise InvalidLinkError
            link.used_at = utcnow()
        return link
