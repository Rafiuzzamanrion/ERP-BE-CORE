from uuid import UUID

from fastapi import APIRouter, Depends, status

from app.core.config import settings
from app.core.rate_limiter import rate_limit
from app.core.responses import ApiResponse
from app.modules.auth.dependencies.auth_dependency import (
    AuthServiceDep,
    CurrentUser,
    SessionServiceDep,
    TwoFactorServiceDep,
)
from app.modules.auth.exceptions import GoogleDisabledError, GoogleNotImplementedError
from app.modules.auth.schemas.auth_schema import (
    ChallengePublic,
    GoogleInput,
    InviteAccept,
    LoginInput,
    MePublic,
    PasswordChange,
    PasswordForgot,
    PasswordReset,
    RefreshInput,
    RegisterInput,
    SessionPublic,
    SwitchTenantInput,
    TokenPair,
    TwoFactorResend,
    TwoFactorVerify,
)

router = APIRouter(prefix="/auth", tags=["Auth"])


def limit(name: str, count: int, minutes: int):
    return Depends(rate_limit(f"auth-{name}", count, minutes * 60))


@router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    dependencies=[limit("register", 10, 60)],
)
async def register(
    data: RegisterInput, service: AuthServiceDep
) -> ApiResponse[ChallengePublic]:
    return ApiResponse(
        message="Enter the code from your email", data=await service.register(data)
    )


@router.post("/login", dependencies=[limit("login", 30, 15)])
async def login(
    data: LoginInput, service: AuthServiceDep
) -> ApiResponse[TokenPair | ChallengePublic]:
    return ApiResponse(data=await service.login(data))


@router.post("/google", dependencies=[limit("google", 30, 15)])
async def google_sign_in(_data: GoogleInput) -> ApiResponse[TokenPair]:
    if not settings.GOOGLE_SIGN_IN_ENABLED:
        raise GoogleDisabledError
    raise GoogleNotImplementedError


@router.post("/2fa/verify", dependencies=[limit("2fa", 30, 15)])
async def verify_two_factor(
    data: TwoFactorVerify, service: AuthServiceDep
) -> ApiResponse[TokenPair]:
    return ApiResponse(data=await service.verify_two_factor(data))


@router.post("/2fa/resend", dependencies=[limit("2fa-resend", 10, 15)])
async def resend_two_factor(
    data: TwoFactorResend, service: TwoFactorServiceDep
) -> ApiResponse[None]:
    await service.resend(data.challenge_id)
    return ApiResponse(message="A new code is on its way", data=None)


@router.post("/refresh", dependencies=[limit("refresh", 120, 15)])
async def refresh(
    data: RefreshInput, service: SessionServiceDep
) -> ApiResponse[TokenPair]:
    return ApiResponse(data=await service.refresh(data.refresh_token))


@router.post("/logout", dependencies=[limit("logout", 60, 15)])
async def logout(data: RefreshInput, service: SessionServiceDep) -> ApiResponse[None]:
    await service.end(data.refresh_token)
    return ApiResponse(message="Signed out", data=None)


@router.post("/switch-tenant")
async def switch_tenant(
    data: SwitchTenantInput, service: SessionServiceDep, user: CurrentUser
) -> ApiResponse[TokenPair]:
    pair = await service.switch_tenant(data.refresh_token, user.user_id, data.tenant_id)
    return ApiResponse(data=pair)


@router.post(
    "/password/forgot",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[limit("forgot", 10, 60)],
)
async def forgot_password(
    data: PasswordForgot, service: AuthServiceDep
) -> ApiResponse[None]:
    await service.forgot_password(data.email)
    return ApiResponse(
        message="If this account exists, a link is on its way", data=None
    )


@router.post("/password/reset", dependencies=[limit("reset", 10, 60)])
async def reset_password(
    data: PasswordReset, service: AuthServiceDep
) -> ApiResponse[None]:
    await service.reset_password(data)
    return ApiResponse(message="Password changed. Sign in again.", data=None)


@router.post("/password/change", dependencies=[limit("password", 30, 15)])
async def change_password(
    data: PasswordChange, service: AuthServiceDep, user: CurrentUser
) -> ApiResponse[None]:
    """The access token stops working. Renew it with the refresh token."""
    await service.change_password(user, data)
    return ApiResponse(message="Password changed", data=None)


@router.get("/sessions")
async def list_sessions(
    service: SessionServiceDep, user: CurrentUser
) -> ApiResponse[list[SessionPublic]]:
    sessions = await service.list_open(user.user_id, user.claims.session_id)
    return ApiResponse(data=sessions)


@router.delete("/sessions/{session_id}")
async def end_session(
    session_id: UUID, service: SessionServiceDep, user: CurrentUser
) -> ApiResponse[None]:
    await service.end_one(user.user_id, session_id)
    return ApiResponse(message="Session ended", data=None)


@router.post("/invites/accept", dependencies=[limit("invite", 20, 60)])
async def accept_invite(
    data: InviteAccept, service: AuthServiceDep
) -> ApiResponse[None]:
    await service.accept_invite(data)
    return ApiResponse(message="Welcome! You can sign in now.", data=None)


@router.get("/me")
async def me(service: AuthServiceDep, user: CurrentUser) -> ApiResponse[MePublic]:
    return ApiResponse(data=await service.me(user))
