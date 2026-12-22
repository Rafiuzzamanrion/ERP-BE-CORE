from uuid import UUID

from sqlalchemy import update

from app.core.base_repository import BaseRepository
from app.core.timezone import utcnow
from app.modules.auth.constants import LinkPurpose
from app.modules.auth.models.auth_model import (
    ConsentRecord,
    OneTimeLink,
    RefreshToken,
    TwoFactorChallenge,
)


class RefreshTokenRepository(BaseRepository[RefreshToken]):
    model = RefreshToken

    async def lock_by_hash(self, token_hash: str) -> RefreshToken | None:
        return await self.session.scalar(
            self.query().where(RefreshToken.token_hash == token_hash).with_for_update()
        )

    async def revoke_session(self, session_id: UUID) -> None:
        await self._revoke(RefreshToken.session_id == session_id)

    async def revoke_user(self, user_id: UUID) -> None:
        await self._revoke(RefreshToken.user_id == user_id)

    async def _revoke(self, condition) -> None:
        await self.session.execute(
            update(RefreshToken)
            .where(condition, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=utcnow())
        )


class TwoFactorChallengeRepository(BaseRepository[TwoFactorChallenge]):
    model = TwoFactorChallenge


class OneTimeLinkRepository(BaseRepository[OneTimeLink]):
    model = OneTimeLink

    async def lock_valid(
        self, token_hash: str, purpose: LinkPurpose
    ) -> OneTimeLink | None:
        return await self.session.scalar(
            self.query()
            .where(
                OneTimeLink.token_hash == token_hash,
                OneTimeLink.purpose == purpose,
                OneTimeLink.used_at.is_(None),
                OneTimeLink.expires_at > utcnow(),
            )
            .with_for_update()
        )

    async def close_open(
        self, user_id: UUID, tenant_id: UUID | None, purpose: LinkPurpose
    ) -> None:
        """Only the newest link works."""
        await self.session.execute(
            update(OneTimeLink)
            .where(
                OneTimeLink.user_id == user_id,
                OneTimeLink.tenant_id.is_not_distinct_from(tenant_id),
                OneTimeLink.purpose == purpose,
                OneTimeLink.used_at.is_(None),
            )
            .values(used_at=utcnow())
        )


class ConsentRecordRepository(BaseRepository[ConsentRecord]):
    model = ConsentRecord
