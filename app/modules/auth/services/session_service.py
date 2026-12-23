from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid7

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.context import get_context
from app.core.database import on_commit, transaction
from app.core.redis import get_redis
from app.core.security import create_access_token, hash_token, new_token
from app.core.tenancy import set_tenant
from app.core.timezone import utcnow
from app.modules.auth.exceptions import (
    InvalidRefreshTokenError,
    NotAMemberError,
    RefreshTokenReusedError,
    SessionNotFoundError,
)
from app.modules.auth.models.auth_model import RefreshToken
from app.modules.auth.repositories.auth_repository import RefreshTokenRepository
from app.modules.auth.schemas.auth_schema import (
    Principal,
    SessionPublic,
    TokenPair,
)
from app.modules.auth.services.sign_in_log_service import (
    SignInEvent,
    SignInLogService,
)
from app.modules.rbac.services.rbac_service import RbacService
from app.modules.users.constants import MembershipStatus
from app.modules.users.services.membership_service import MembershipService
from app.modules.users.services.user_service import UserService


def _time_of(session_id: UUID) -> datetime:
    """A session's id is a UUIDv7: its first 48 bits are the milliseconds of its start.

    Not `session_id.time`, which is wrong for the UUID class of the database driver.
    """
    return datetime.fromtimestamp((session_id.int >> 80) / 1000, UTC)


def _revoked_key(session_id: UUID) -> str:
    return f"erp:session:revoked:{session_id}"


async def is_session_revoked(session_id: UUID) -> bool:
    return bool(await get_redis().exists(_revoked_key(session_id)))


async def _mark_revoked(session_id: UUID) -> None:
    # Access tokens cannot be recalled, so remember the session until the last one dies.
    await get_redis().set(_revoked_key(session_id), "1", ex=settings.JWT_ACCESS_TTL)


class SessionService:
    """Access and refresh tokens.

    Each refresh token works once. If a used one comes back, someone has a copy, and as
    we cannot tell who, the whole session ends.
    """

    def __init__(self, session: AsyncSession):
        self.session = session
        self.tokens = RefreshTokenRepository(session)
        self.users = UserService(session)
        self.members = MembershipService(session)
        self.rbac = RbacService(session)
        self.log = SignInLogService(session)

    async def start(
        self,
        user_id: UUID,
        tenant_id: UUID | None,
        *,
        two_factor: bool,
        session_id: UUID | None = None,
    ) -> TokenPair:
        async with transaction(self.session):
            await self.users.mark_login(user_id)
            return await self._issue(
                user_id, tenant_id, session_id or uuid7(), two_factor=two_factor
            )

    async def refresh(self, raw_token: str) -> TokenPair:
        return await self._rotate(raw_token)

    async def switch_tenant(
        self, raw_token: str, user_id: UUID, tenant_id: UUID
    ) -> TokenPair:
        memberships = await self.members.list_of_user(user_id)
        if not any(
            m.tenant_id == tenant_id and m.status is MembershipStatus.ACTIVE
            for m in memberships
        ):
            raise NotAMemberError
        return await self._rotate(raw_token, owner_id=user_id, tenant_id=tenant_id)

    async def end(self, raw_token: str) -> None:
        async with transaction(self.session):
            token = await self.tokens.lock_by_hash(hash_token(raw_token))
            if token is None:
                return
            was_open = token.revoked_at is None
            await self._end_session(token.session_id)
            if was_open:
                get_context().actor_id = token.user_id
                await self.log.record(
                    SignInEvent.LOGOUT, token.user_id, token.tenant_id
                )

    async def end_all(self, user_id: UUID) -> None:
        """Access tokens die too, because the caller also raises `token_version`."""
        async with transaction(self.session):
            await self.tokens.revoke_user(user_id)

    async def end_others(self, user_id: UUID, keep: UUID) -> None:
        """Like `end_all`, except for the session the person is using."""
        async with transaction(self.session):
            await self.tokens.revoke_others(user_id, keep)

    async def list_open(self, user_id: UUID, current: UUID) -> list[SessionPublic]:
        """The caller's own session first, then the most recently used ones."""
        sessions = [
            SessionPublic(
                id=token.session_id,
                started_at=_time_of(token.session_id),
                last_seen_at=token.created_at,
                ip=token.ip,
                user_agent=token.user_agent,
                current=token.session_id == current,
            )
            for token in await self.tokens.list_open(user_id)
        ]
        return sorted(sessions, key=lambda session: not session.current)

    async def end_one(self, principal: Principal, session_id: UUID) -> None:
        async with transaction(self.session):
            tokens = await self.tokens.list_open(principal.user_id)
            if session_id not in {token.session_id for token in tokens}:
                raise SessionNotFoundError
            await self._end_session(session_id)
            await self.log.record_session_end(session_id, principal.claims.tenant_id)

    async def _rotate(
        self,
        raw_token: str,
        *,
        owner_id: UUID | None = None,
        tenant_id: UUID | None = None,
    ) -> TokenPair:
        async with transaction(self.session):
            token = await self.tokens.lock_by_hash(hash_token(raw_token))
            if token is None or token.expires_at <= utcnow():
                raise InvalidRefreshTokenError
            if owner_id and token.user_id != owner_id:
                raise InvalidRefreshTokenError
            user = await self.users.find(token.user_id)
            reused = token.used_at is not None
            if reused:
                await self._end_session(token.session_id)
                await self.log.record(
                    SignInEvent.TOKEN_REUSE,
                    token.user_id,
                    token.tenant_id,
                    session=token.session_id,
                )
            elif token.revoked_at or user is None or not user.is_active:
                raise InvalidRefreshTokenError
            else:
                token.used_at = utcnow()
                pair = await self._issue(
                    user.id,
                    tenant_id or token.tenant_id,
                    token.session_id,
                    two_factor=token.two_factor,
                )
                if tenant_id and tenant_id != token.tenant_id:
                    await self.log.record(SignInEvent.TENANT_SWITCH, user.id, tenant_id)
        # Outside the block, or the error would undo the revocation.
        if reused:
            raise RefreshTokenReusedError
        return pair

    async def _end_session(self, session_id: UUID) -> None:
        await self.tokens.revoke_session(session_id)
        on_commit(self.session, lambda: _mark_revoked(session_id))

    async def _issue(
        self,
        user_id: UUID,
        tenant_id: UUID | None,
        session_id: UUID,
        *,
        two_factor: bool,
    ) -> TokenPair:
        user = await self.users.get(user_id)
        raw_token = new_token()
        context = get_context()
        await self.tokens.add(
            RefreshToken(
                user_id=user.id,
                session_id=session_id,
                tenant_id=tenant_id,
                token_hash=hash_token(raw_token),
                two_factor=two_factor,
                expires_at=utcnow() + timedelta(seconds=settings.JWT_REFRESH_TTL),
                ip=context.ip,
                user_agent=context.user_agent,
            )
        )
        return TokenPair(
            access_token=create_access_token(
                user_id=user.id,
                tenant_id=tenant_id,
                session_id=session_id,
                token_version=user.token_version,
                roles_version=await self._roles_version(user.id, tenant_id),
                two_factor=two_factor,
            ),
            refresh_token=raw_token,
            expires_in=settings.JWT_ACCESS_TTL,
        )

    async def _roles_version(self, user_id: UUID, tenant_id: UUID | None) -> int:
        """Lets the client notice that its copy of the permissions is out of date."""
        if tenant_id is None:
            return 0
        await set_tenant(self.session, tenant_id)
        membership = await self.members.find_for_user(user_id)
        if membership is None:
            return 0
        return (await self.rbac.get_access(membership.id)).roles_version
