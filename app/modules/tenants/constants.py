from enum import StrEnum

from app.core.permissions import PermissionDef

TENANT_READ = "tenants.tenant.read"
# Whoever holds this owns the tenant: the last holder cannot be removed.
TENANT_MANAGE = "tenants.tenant.manage"

PERMISSIONS = [
    PermissionDef(TENANT_READ, "See the company's details and modules"),
    PermissionDef(TENANT_MANAGE, "Manage the company and its subscription"),
]

# Every module that can be sold. A module is usable once a tenant is granted it.
MODULE_REGISTRY: dict[str, str] = {
    "hrm": "Human resources",
    "crm": "Customer relations",
    "lms": "Learning",
    "tasks": "Tasks and goals",
    "pos": "Point of sale",
}

TRIAL_PLAN = "trial"


class TenantStatus(StrEnum):
    ACTIVE = "active"
    SUSPENDED = "suspended"


class SubscriptionStatus(StrEnum):
    TRIALING = "trialing"
    ACTIVE = "active"
    PAST_DUE = "past_due"
    CANCELLED = "cancelled"


class ModuleStatus(StrEnum):
    ACTIVE = "active"
    REVOKED = "revoked"
