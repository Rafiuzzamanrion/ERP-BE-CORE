from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, Field

from app.core.pagination import ListQuery
from app.core.types import (
    Email,
    InputModel,
    Locale,
    Name,
    PublicModel,
    TimezoneName,
)
from app.modules.tenants.constants import (
    TRIAL_PLAN,
    ModuleStatus,
    SubscriptionStatus,
    TenantStatus,
)


class TenantCreate(InputModel):
    name: Name
    owner_name: Name
    owner_email: Email
    plan_code: str = TRIAL_PLAN


class TenantUpdate(InputModel):
    name: Name | None = None
    timezone: TimezoneName | None = None
    locale: Locale | None = None


class PlanChange(InputModel):
    plan_code: str = Field(max_length=40)


class PlanUpdate(InputModel):
    """Only the price and the user limit can be cleared."""

    name: Name | None = None
    price_minor: int | None = Field(None, ge=0, le=10**12)
    period_days: int | None = Field(None, ge=1, le=3660)
    max_users: int | None = Field(None, ge=1, le=1_000_000)
    module_codes: list[str] | None = Field(None, max_length=50)


class TenantSuspend(InputModel):
    reason: str = Field(min_length=3, max_length=255)


class ModuleGrant(InputModel):
    valid_until: AwareDatetime | None = None


class TenantListQuery(ListQuery):
    search: str | None = Field(None, max_length=120)
    status: TenantStatus | None = None
    plan: str | None = Field(None, max_length=40)
    sort: Literal["name", "-name", "created_at", "-created_at"] = "-created_at"


class PlanSummary(PublicModel):
    code: str
    name: str


class TenantPublic(PublicModel):
    id: UUID
    name: str
    slug: str
    status: TenantStatus
    suspended_at: datetime | None
    suspension_reason: str | None
    timezone: str
    currency: str
    locale: str
    logo_url: str | None
    created_at: datetime


class TenantListItem(TenantPublic):
    plan: PlanSummary


class TenantModulePublic(PublicModel):
    module_code: str
    status: ModuleStatus
    valid_until: datetime | None


class SubscriptionPublic(PublicModel):
    status: SubscriptionStatus
    period_start: datetime
    period_end: datetime


class TenantDetail(TenantListItem):
    subscription: SubscriptionPublic
    modules: list[TenantModulePublic]


class PlatformTenantDetail(TenantDetail):
    member_count: int


class PlanPublic(PublicModel):
    code: str
    name: str
    price_minor: int | None
    currency: str
    period_days: int
    module_codes: list[str]
    max_users: int | None
