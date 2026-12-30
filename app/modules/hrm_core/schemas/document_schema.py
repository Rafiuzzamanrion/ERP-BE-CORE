from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, Field

from app.core.types import InputModel, PublicModel
from app.modules.hrm_core.constants import ExpiryState, LinkUse
from app.modules.hrm_core.schemas.common_schema import Ref, optional_text
from app.modules.hrm_core.schemas.employee_schema import Day


class DocumentInput(InputModel):
    """Comes as form fields next to the file."""

    document_type_id: UUID
    title: str = Field(min_length=1, max_length=160)
    number: optional_text(60) = None
    issued_on: Day | None = None
    expires_on: Day | None = None


class LinkInput(InputModel):
    use: LinkUse


class SignedLink(BaseModel):
    url: str
    expires_in: int = Field(description="Seconds")


class DocumentPublic(PublicModel):
    """Never holds the address of the file: ask for a link, which is audited."""

    id: UUID
    employee_id: UUID
    type: Ref
    title: str
    number: str | None = Field(description="Masked")
    issued_on: date | None
    expires_on: date | None
    expiry: ExpiryState
    days_left: int | None
    version: int
    file_name: str
    content_type: str
    size: int
    can_preview: bool
    uploaded_by: str | None
    created_at: datetime
    archived_at: datetime | None
