from datetime import datetime
from uuid import UUID

from pydantic import AwareDatetime, Field

from app.core.pagination import ListQuery
from app.core.types import Email, InputModel, Name, PublicModel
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


class TenantSuspend(InputModel):
    reason: str = Field(min_length=3, max_length=255)


class ModuleGrant(InputModel):
    valid_until: AwareDatetime | None = None


class TenantListQuery(ListQuery):
    search: str | None = Field(None, max_length=120)
    status: TenantStatus | None = None


class TenantPublic(PublicModel):
    id: UUID
    name: str
    slug: str
    status: TenantStatus
    suspended_at: datetime | None
    suspension_reason: str | None
    timezone: str
    currency: str
    created_at: datetime


class TenantModulePublic(PublicModel):
    module_code: str
    status: ModuleStatus
    valid_until: datetime | None


class SubscriptionPublic(PublicModel):
    status: SubscriptionStatus
    period_start: datetime
    period_end: datetime


class TenantDetail(TenantPublic):
    subscription: SubscriptionPublic
    modules: list[TenantModulePublic]


class PlanPublic(PublicModel):
    code: str
    name: str
    price_minor: int | None
    currency: str
    period_days: int
    module_codes: list[str]
