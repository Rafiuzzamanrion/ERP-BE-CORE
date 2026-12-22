"""Identity tables. They belong to a person, not a tenant, so RLS does not apply.

Where a `tenant_id` appears it only remembers which tenant a session or link is for.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.base_model import Base, enum_type
from app.modules.auth.constants import ConsentDocument, LinkPurpose


def _user_fk() -> Mapped[UUID]:
    return mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)


class RefreshToken(Base):
    """One use each. All tokens that descend from one sign-in share a session id."""

    __tablename__ = "refresh_tokens"

    user_id: Mapped[UUID] = _user_fk()
    session_id: Mapped[UUID] = mapped_column(index=True)
    tenant_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE")
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    two_factor: Mapped[bool]
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]
    ip: Mapped[str | None] = mapped_column(String(45))
    user_agent: Mapped[str | None] = mapped_column(String(255))


class TwoFactorChallenge(Base):
    __tablename__ = "two_factor_challenges"

    user_id: Mapped[UUID] = _user_fk()
    # Empty until the worker has created and emailed the code.
    code_hash: Mapped[str | None] = mapped_column(String(64))
    attempts: Mapped[int] = mapped_column(default=0)
    expires_at: Mapped[datetime]
    closed_at: Mapped[datetime | None]


class OneTimeLink(Base):
    __tablename__ = "one_time_links"

    user_id: Mapped[UUID] = _user_fk()
    tenant_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE")
    )
    purpose: Mapped[LinkPurpose] = mapped_column(enum_type(LinkPurpose, "purpose"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]


class ConsentRecord(Base):
    """Proof of which legal text someone accepted, and when."""

    __tablename__ = "consent_records"

    user_id: Mapped[UUID] = _user_fk()
    document: Mapped[ConsentDocument] = mapped_column(
        enum_type(ConsentDocument, "document")
    )
    version: Mapped[str] = mapped_column(String(20))
    ip: Mapped[str | None] = mapped_column(String(45))
    withdrawn_at: Mapped[datetime | None]
