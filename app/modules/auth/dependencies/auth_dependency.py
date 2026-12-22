"""Guards for routes: who is calling, in which tenant, and with which rights."""

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.dependencies import DbSession
from app.core.exceptions import ForbiddenError, UnauthorizedError
from app.modules.auth.schemas.auth_schema import Principal, TenantContext
from app.modules.auth.services.access_service import AccessService
from app.modules.auth.services.auth_service import AuthService
from app.modules.auth.services.session_service import SessionService
from app.modules.auth.services.two_factor_service import TwoFactorService
from app.modules.tenants.services.tenant_service import TenantService

bearer = HTTPBearer(auto_error=False, description="The access token")


def get_auth_service(session: DbSession) -> AuthService:
    return AuthService(session)


def get_session_service(session: DbSession) -> SessionService:
    return SessionService(session)


def get_two_factor_service(session: DbSession) -> TwoFactorService:
    return TwoFactorService(session)


def get_access_service(session: DbSession) -> AccessService:
    return AccessService(session)


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
SessionServiceDep = Annotated[SessionService, Depends(get_session_service)]
TwoFactorServiceDep = Annotated[TwoFactorService, Depends(get_two_factor_service)]
AccessServiceDep = Annotated[AccessService, Depends(get_access_service)]


async def get_current_user(
    service: AccessServiceDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> Principal:
    if credentials is None:
        raise UnauthorizedError
    return await service.authenticate(credentials.credentials)


CurrentUser = Annotated[Principal, Depends(get_current_user)]


async def get_current_tenant(
    service: AccessServiceDep, user: CurrentUser
) -> TenantContext:
    return await service.enter_tenant(user)


CurrentTenant = Annotated[TenantContext, Depends(get_current_tenant)]


def require_permissions(*permissions: str) -> Callable[..., Awaitable[None]]:
    """The member needs every one of these. Use `tenant.scope(code)` for how widely."""

    async def check(tenant: CurrentTenant) -> None:
        if any(code not in tenant.access.permissions for code in permissions):
            raise ForbiddenError

    return check


def require_module(code: str) -> Callable[..., Awaitable[None]]:
    """The tenant needs this module, active and not past its end date."""

    async def check(tenant: CurrentTenant, session: DbSession) -> None:
        await TenantService(session).check_module(tenant.tenant_id, code)

    return check


def require_platform_permission(permission: str) -> Callable[..., Awaitable[None]]:
    async def check(service: AccessServiceDep, user: CurrentUser) -> None:
        await service.check_platform_permission(user, permission)

    return check
