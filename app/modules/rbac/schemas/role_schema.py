from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BaseModel, Field

from app.core.permissions import Scope
from app.core.types import InputModel, Name, PublicModel
from app.modules.rbac.constants import PERMISSIONS


def _check_grants(value: dict[str, Scope]) -> dict[str, Scope]:
    for code, scope in value.items():
        if code not in PERMISSIONS:
            raise ValueError(f"Unknown permission: {code}")
        if scope not in PERMISSIONS[code].scopes:
            raise ValueError(f"{code} does not support the scope {scope}")
    return value


Grants = Annotated[dict[str, Scope], AfterValidator(_check_grants)]


class Access(BaseModel):
    """What one member may do in one tenant: all of their roles combined."""

    permissions: dict[str, Scope]
    requires_two_factor: bool
    roles_version: int


class PermissionPublic(BaseModel):
    code: str
    module: str
    description: str
    scopes: list[Scope]
    owner_only: bool


class RoleCreate(InputModel):
    name: Name
    description: str = Field("", max_length=255)
    permissions: Grants
    requires_two_factor: bool = False


class RoleUpdate(InputModel):
    name: Name | None = None
    description: str | None = Field(None, max_length=255)
    permissions: Grants | None = None
    requires_two_factor: bool | None = None


class RoleSummary(PublicModel):
    id: UUID
    code: str
    name: str


class RolePublic(RoleSummary):
    description: str
    member_count: int
    module: str | None
    is_system: bool
    requires_two_factor: bool
    permissions: dict[str, Scope]
