import jwt
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import get_context
from app.core.exceptions import ForbiddenError
from app.core.security import decode_access_token
from app.core.tenancy import set_tenant
from app.modules.auth.exceptions import (
    InvalidTokenError,
    NotAMemberError,
    NoTenantError,
    TokenExpiredError,
    TwoFactorRequiredError,
)
from app.modules.auth.schemas.auth_schema import Principal, TenantContext
from app.modules.auth.services.session_service import is_session_revoked
from app.modules.rbac.services.rbac_service import RbacService
from app.modules.tenants.constants import TenantStatus
from app.modules.tenants.exceptions import TenantSuspendedError
from app.modules.tenants.services.tenant_service import TenantService
from app.modules.users.constants import MembershipStatus
from app.modules.users.services.membership_service import MembershipService
from app.modules.users.services.user_service import UserService


class AccessService:
    """Decides who a request comes from and what it may do.

    Suspending, deactivating or changing roles works at once, because nothing but the
    identity is taken from the token.
    """

    def __init__(self, session: AsyncSession):
        self.session = session
        self.users = UserService(session)
        self.members = MembershipService(session)
        self.tenants = TenantService(session)
        self.rbac = RbacService(session)

    async def authenticate(self, token: str) -> Principal:
        try:
            claims = decode_access_token(token)
        except jwt.ExpiredSignatureError:
            raise TokenExpiredError from None
        except jwt.PyJWTError, KeyError, ValueError:
            raise InvalidTokenError from None
        user = await self.users.find(claims.user_id)
        if (
            user is None
            or not user.is_active
            or user.token_version != claims.token_version
            or await is_session_revoked(claims.session_id)
        ):
            raise InvalidTokenError
        get_context().actor_id = user.id
        return Principal(user_id=user.id, claims=claims)

    async def enter_tenant(self, principal: Principal) -> TenantContext:
        """Check the membership, and put the database session inside the tenant."""
        tenant_id = principal.claims.tenant_id
        if tenant_id is None:
            raise NoTenantError
        tenant = await self.tenants.get(tenant_id)
        await set_tenant(self.session, tenant_id)
        membership = await self.members.find_for_user(principal.user_id)
        if membership is None or membership.status is not MembershipStatus.ACTIVE:
            raise NotAMemberError
        if tenant.status is TenantStatus.SUSPENDED:
            raise TenantSuspendedError
        access = await self.rbac.get_access(membership.id)
        # The role may have been given after this person signed in without a code.
        if access.requires_two_factor and not principal.claims.two_factor:
            raise TwoFactorRequiredError
        return TenantContext(
            user_id=principal.user_id,
            tenant_id=tenant_id,
            membership_id=membership.id,
            access=access,
        )

    async def check_platform_permission(
        self, principal: Principal, permission: str
    ) -> None:
        role = await self.rbac.get_platform_role(principal.user_id)
        if permission not in self.rbac.platform_permissions(role):
            raise ForbiddenError
        if not principal.claims.two_factor:
            raise TwoFactorRequiredError
