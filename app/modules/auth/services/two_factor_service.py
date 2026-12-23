from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import on_commit, transaction
from app.core.exceptions import AppException, RateLimitedError
from app.core.queue import enqueue_job
from app.core.rate_limiter import hit
from app.core.security import codes_match, hash_code, new_code
from app.core.tenancy import set_tenant
from app.core.timezone import utcnow
from app.modules.auth.constants import (
    CODE_LIMIT,
    CODE_MAX_ATTEMPTS,
    CODE_TTL,
    RESEND_LIMIT,
)
from app.modules.auth.exceptions import (
    CodeExpiredError,
    CodeLockedError,
    InvalidCodeError,
)
from app.modules.auth.models.auth_model import TwoFactorChallenge
from app.modules.auth.repositories.auth_repository import TwoFactorChallengeRepository
from app.modules.auth.services.sign_in_log_service import (
    SignInEvent,
    SignInLogService,
)
from app.modules.notifications.services.email_service import EmailService
from app.modules.rbac.services.rbac_service import RbacService
from app.modules.users.constants import MembershipStatus
from app.modules.users.services.membership_service import MembershipService
from app.modules.users.services.user_service import UserService

SEND_CODE_JOB = "send_two_factor_code"


class TwoFactorService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.challenges = TwoFactorChallengeRepository(session)
        self.users = UserService(session)
        self.members = MembershipService(session)
        self.rbac = RbacService(session)
        self.email = EmailService(session)
        self.log = SignInLogService(session)

    async def is_required(self, user_id: UUID) -> bool:
        """For platform staff, and for any role marked as needing it, in any tenant."""
        if await self.rbac.get_platform_role(user_id):
            return True
        for membership in await self.members.list_of_user(user_id):
            if membership.status is MembershipStatus.ACTIVE:
                await set_tenant(self.session, membership.tenant_id)
                access = await self.rbac.get_access(membership.id)
                if access.requires_two_factor:
                    return True
        return False

    async def start(self, user_id: UUID) -> TwoFactorChallenge:
        async with transaction(self.session):
            challenge = await self.challenges.add(
                TwoFactorChallenge(user_id=user_id, expires_at=utcnow() + CODE_TTL)
            )
            self._send_later(challenge.id)
        return challenge

    async def resend(self, challenge_id: UUID) -> None:
        challenge = await self.challenges.get(challenge_id)
        # An unknown id gets the same answer as a real one.
        if challenge and not challenge.closed_at and challenge.expires_at > utcnow():
            await hit(f"2fa-resend:{challenge.user_id}", *RESEND_LIMIT)
            async with transaction(self.session):
                self._send_later(challenge_id)

    async def send_code(self, challenge_id: UUID) -> None:
        """Runs in the worker, so that the code itself never enters a queue."""
        async with transaction(self.session):
            challenge = await self.challenges.get(challenge_id, for_update=True)
            if challenge is None or challenge.closed_at:
                return
            code = new_code()
            challenge.code_hash = hash_code(code, challenge.id)
            user = await self.users.get(challenge.user_id)
            await self.email.send(
                "two_factor_code",
                user.email,
                name=user.name,
                code=code,
                minutes=int(CODE_TTL.total_seconds() // 60),
            )

    async def verify(self, challenge_id: UUID, code: str) -> UUID:
        """Return the user id. A wrong code counts, even though it raises."""
        async with transaction(self.session):
            challenge = await self.challenges.get(challenge_id, for_update=True)
            if challenge is None or challenge.expires_at <= utcnow():
                raise CodeExpiredError
            if challenge.closed_at:
                raise CodeLockedError
            error = await self._check(challenge, code)
        # Outside the block, or the error would undo what was counted.
        if error is None:
            return challenge.user_id
        is_wrong = isinstance(error, InvalidCodeError)
        event = SignInEvent.CODE_FAILURE if is_wrong else SignInEvent.CODE_LOCKOUT
        await self.log.record_failure(event, challenge.user_id)
        raise error

    async def _check(
        self, challenge: TwoFactorChallenge, code: str
    ) -> AppException | None:
        try:
            # Across challenges, or a new sign-in would give five fresh guesses.
            await hit(f"2fa:{challenge.user_id}", *CODE_LIMIT)
        except RateLimitedError as exc:
            return exc
        if challenge.code_hash and codes_match(code, challenge.id, challenge.code_hash):
            challenge.closed_at = utcnow()
            return None
        challenge.attempts += 1
        if challenge.attempts < CODE_MAX_ATTEMPTS:
            return InvalidCodeError()
        challenge.closed_at = utcnow()
        return CodeLockedError()

    def _send_later(self, challenge_id: UUID) -> None:
        on_commit(self.session, lambda: enqueue_job(SEND_CODE_JOB, str(challenge_id)))
