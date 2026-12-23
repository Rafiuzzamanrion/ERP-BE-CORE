from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.core.permissions import Scope
from app.core.security import AccessClaims
from app.core.types import Email, InputModel, Name, NewPassword, Phone
from app.modules.rbac.schemas.role_schema import Access
from app.modules.users.schemas.user_schema import ProfilePublic

Secret = Field(min_length=1, max_length=256)


@dataclass(frozen=True)
class Principal:
    """Who is calling."""

    user_id: UUID
    claims: AccessClaims


@dataclass(frozen=True)
class TenantContext:
    """Who is calling, in which tenant, and what they may do there."""

    user_id: UUID
    tenant_id: UUID
    membership_id: UUID
    access: Access

    def scope(self, permission: str) -> Scope:
        return self.access.permissions[permission]


class RegisterInput(InputModel):
    company_name: Name
    name: Name
    email: Email
    phone: Phone | None = None
    password: NewPassword
    accept_terms: Literal[True]


class LoginInput(InputModel):
    identifier: str = Field(
        min_length=3, max_length=254, description="Email or phone number"
    )
    password: str = Secret


class TwoFactorVerify(InputModel):
    challenge_id: UUID
    code: str = Field(pattern=r"^\d{6}$")


class TwoFactorResend(InputModel):
    challenge_id: UUID


class RefreshInput(InputModel):
    refresh_token: str = Secret


class SwitchTenantInput(InputModel):
    tenant_id: UUID
    refresh_token: str = Secret


class PasswordForgot(InputModel):
    email: Email


class PasswordReset(InputModel):
    token: str = Secret
    password: NewPassword


class PasswordChange(InputModel):
    current_password: str = Secret
    new_password: NewPassword


class InviteAccept(InputModel):
    token: str = Secret
    password: NewPassword | None = None
    accept_terms: Literal[True]


class GoogleInput(InputModel):
    id_token: str = Field(min_length=1, max_length=4096)


class TokenPair(BaseModel):
    status: Literal["signed_in"] = "signed_in"
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105
    expires_in: int


class ChallengePublic(BaseModel):
    status: Literal["two_factor_required"] = "two_factor_required"
    challenge_id: UUID
    email_hint: str
    expires_at: datetime


type SignInResult = TokenPair | ChallengePublic


class SessionPublic(BaseModel):
    id: UUID
    started_at: datetime
    last_seen_at: datetime
    ip: str | None
    user_agent: str | None
    current: bool


class TenantOption(BaseModel):
    id: UUID
    name: str
    slug: str
    suspended: bool


class MePublic(BaseModel):
    user: ProfilePublic
    tenants: list[TenantOption]
    platform_permissions: list[str]
    two_factor_required: bool
    tenant_id: UUID | None
    permissions: dict[str, Scope]
    modules: list[str]
