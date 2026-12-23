from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, Field

from app.core.pagination import ListQuery
from app.core.types import InputModel, PublicModel


class AuditLogFilter(InputModel):
    action: str | None = Field(
        None, max_length=80, description='"auth." finds all that start with it'
    )
    entity_type: str | None = Field(None, max_length=80)
    entity_id: UUID | None = None
    actor_id: UUID | None = None
    search: str | None = Field(
        None,
        max_length=120,
        description="Name or email of who did it, or whose account it is",
    )
    created_from: AwareDatetime | None = None
    created_to: AwareDatetime | None = Field(None, description="Not included")
    sort: Literal["created_at", "-created_at"] = "-created_at"


class AuditLogListQuery(ListQuery, AuditLogFilter):
    pass


class AuditLogPublic(PublicModel):
    id: UUID
    tenant_id: UUID | None
    tenant_name: str | None = Field(None, description="Only in the platform log")
    actor_id: UUID | None
    actor_name: str | None = None
    actor_email: str | None = None
    action: str
    entity_type: str
    entity_id: UUID | None
    entity_name: str | None = Field(None, description="When it is an account")
    entity_email: str | None = None
    changes: dict
    ip: str | None
    request_id: str
    created_at: datetime
