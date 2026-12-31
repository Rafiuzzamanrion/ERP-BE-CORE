from enum import StrEnum

from app.core.permissions import PermissionDef, RoleTemplate, Scope
from app.modules.approvals.constants import EVERY_MEMBER
from app.modules.approvals.constants import PERMISSIONS as APPROVAL_PERMISSIONS
from app.modules.audit.constants import PERMISSIONS as AUDIT_PERMISSIONS
from app.modules.hrm_core.constants import (
    DOCUMENT_MANAGE,
    DOCUMENT_READ,
    EMPLOYEE_CREATE,
    EMPLOYEE_IMPORT,
    EMPLOYEE_READ,
    EMPLOYEE_UPDATE,
    LIFECYCLE_READ,
    LIFECYCLE_REQUEST,
    ORG_READ,
    SENSITIVE_READ,
)
from app.modules.hrm_core.constants import PERMISSIONS as HRM_PERMISSIONS
from app.modules.tenants.constants import PERMISSIONS as TENANT_PERMISSIONS
from app.modules.tenants.constants import TENANT_READ
from app.modules.users.constants import PERMISSIONS as USER_PERMISSIONS
from app.modules.users.constants import USER_INVITE, USER_READ

ROLE_READ = "rbac.role.read"
ROLE_MANAGE = "rbac.role.manage"
ROLE_ASSIGN = "rbac.role.assign"

PERMISSIONS: dict[str, PermissionDef] = {
    permission.code: permission
    for permission in [
        *TENANT_PERMISSIONS,
        *USER_PERMISSIONS,
        PermissionDef(ROLE_READ, "See roles and permissions"),
        PermissionDef(ROLE_MANAGE, "Create, edit and delete custom roles"),
        PermissionDef(ROLE_ASSIGN, "Give roles to users"),
        *AUDIT_PERMISSIONS,
        *APPROVAL_PERMISSIONS,
        *HRM_PERMISSIONS,
    ]
}

# The widest scope that each permission has.
EVERYTHING = {code: p.scopes[-1] for code, p in PERMISSIONS.items()}
# What every member may do without a role, for their own part only.
BASIC_ACCESS: dict[str, Scope] = {**EVERY_MEMBER}
OWNER_ONLY = frozenset(code for code, p in PERMISSIONS.items() if p.owner_only)

OWNER_ROLE = "tenant_owner"

ROLE_TEMPLATES = [
    RoleTemplate(OWNER_ROLE, "Owner", EVERYTHING, requires_two_factor=True),
    RoleTemplate(
        "tenant_admin",
        "Administrator",
        {code: scope for code, scope in EVERYTHING.items() if code not in OWNER_ONLY},
        requires_two_factor=True,
    ),
    RoleTemplate(
        "hr_manager",
        "HR manager",
        dict.fromkeys(
            [TENANT_READ, USER_READ, USER_INVITE, *(p.code for p in HRM_PERMISSIONS)],
            Scope.ALL,
        ),
        module="hrm",
    ),
    # Sees personal numbers masked.
    RoleTemplate(
        "hr_officer",
        "HR officer",
        dict.fromkeys(
            [
                USER_READ,
                ORG_READ,
                EMPLOYEE_READ,
                EMPLOYEE_CREATE,
                EMPLOYEE_UPDATE,
                DOCUMENT_READ,
                DOCUMENT_MANAGE,
                LIFECYCLE_REQUEST,
                LIFECYCLE_READ,
                EMPLOYEE_IMPORT,
            ],
            Scope.ALL,
        ),
        module="hrm",
    ),
    RoleTemplate(
        "payroll_officer",
        "Payroll officer",
        dict.fromkeys([USER_READ, ORG_READ, EMPLOYEE_READ, SENSITIVE_READ], Scope.ALL),
        module="hrm",
    ),
    # People need no permission for their own account (ADR-021).
    RoleTemplate(
        "employee",
        "Employee",
        dict.fromkeys([EMPLOYEE_READ, DOCUMENT_READ, LIFECYCLE_READ], Scope.OWN),
        module="hrm",
    ),
]

PLATFORM_TENANT_READ = "platform.tenant.read"
PLATFORM_TENANT_MANAGE = "platform.tenant.manage"
PLATFORM_MODULE_MANAGE = "platform.module.manage"
PLATFORM_PLAN_MANAGE = "platform.plan.manage"
PLATFORM_AUDIT_READ = "platform.audit.read"
PLATFORM_AUDIT_EXPORT = "platform.audit.export"
PLATFORM_STAFF_MANAGE = "platform.staff.manage"

PLATFORM_ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "platform_owner": frozenset(
        {
            PLATFORM_TENANT_READ,
            PLATFORM_TENANT_MANAGE,
            PLATFORM_MODULE_MANAGE,
            PLATFORM_PLAN_MANAGE,
            PLATFORM_AUDIT_READ,
            PLATFORM_AUDIT_EXPORT,
            PLATFORM_STAFF_MANAGE,
        }
    ),
    # Sees which tenants exist, never their data. Opening a tenant needs the
    # consent flow of ADR-006, which is not built yet.
    "platform_support": frozenset({PLATFORM_TENANT_READ}),
    "platform_billing": frozenset(
        {PLATFORM_TENANT_READ, PLATFORM_MODULE_MANAGE, PLATFORM_PLAN_MANAGE}
    ),
}


class PlatformRole(StrEnum):
    OWNER = "platform_owner"
    SUPPORT = "platform_support"
    BILLING = "platform_billing"
