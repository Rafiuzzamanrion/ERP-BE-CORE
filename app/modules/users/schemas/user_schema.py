from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.core.pagination import ListQuery
from app.core.types import Email, InputModel, Name, Phone, PublicModel, TimezoneName
from app.modules.rbac.schemas.role_schema import RoleSummary
from app.modules.users.constants import MembershipStatus


class UserInvite(InputModel):
    email: Email
    name: Name
    role_ids: list[UUID] = Field(default_factory=list, max_length=20)


class MembershipUpdate(InputModel):
    display_name: Name | None


class MembershipRolesUpdate(InputModel):
    role_ids: list[UUID] = Field(max_length=20)


class UserListQuery(ListQuery):
    search: str | None = Field(None, max_length=120)
    status: MembershipStatus | None = None
    role_id: UUID | None = None
    sort: Literal["name", "-name", "email", "-email", "joined_at", "-joined_at"] = (
        "name"
    )


class ProfileUpdate(InputModel):
    name: Name | None = None
    phone: Phone | None = None
    timezone: TimezoneName | None = None


class ProfilePublic(PublicModel):
    id: UUID
    email: str
    phone: str | None
    name: str
    timezone: str
    locale: str
    avatar_url: str | None


class MemberPublic(BaseModel):
    """A user as their tenant sees them. `id` is the membership's id."""

    id: UUID
    user_id: UUID
    name: str
    email: str
    phone: str | None
    avatar_url: str | None
    status: MembershipStatus
    joined_at: datetime | None
    roles: list[RoleSummary]
