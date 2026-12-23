from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import transaction
from app.core.timezone import utcnow
from app.modules.auth.repositories.auth_repository import (
    OneTimeLinkRepository,
    RefreshTokenRepository,
    TwoFactorChallengeRepository,
)

# Kept a little longer than they work, for questions about yesterday.
GRACE = timedelta(days=1)


class CleanupService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.repositories = [
            RefreshTokenRepository(session),
            TwoFactorChallengeRepository(session),
            OneTimeLinkRepository(session),
        ]

    async def delete_expired(self) -> int:
        """Tokens, codes and links that stopped working. Returns how many."""
        before = utcnow() - GRACE
        async with transaction(self.session):
            return sum(
                [
                    await repository.delete_where(repository.model.expires_at < before)
                    for repository in self.repositories
                ]
            )
