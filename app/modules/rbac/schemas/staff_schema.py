from uuid import UUID

from pydantic import BaseModel, Field

from app.core.pagination import ListQuery
from app.core.types import Email, InputModel
from app.modules.rbac.constants import PlatformRole


class StaffListQuery(ListQuery):
    search: str | None = Field(None, max_length=120)
    role: PlatformRole | None = None


class StaffAssign(InputModel):
    """The person needs an account already."""

    email: Email
    role: PlatformRole


class StaffPublic(BaseModel):
    """`id` is the user's id: a person has one platform role at most."""

    id: UUID
    user_id: UUID
    name: str
    email: str
    role: PlatformRole
