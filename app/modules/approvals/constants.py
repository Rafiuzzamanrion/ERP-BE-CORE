from enum import StrEnum

from app.core.permissions import PermissionDef, Scope

TASK_DECIDE = "approvals.task.decide"
REQUEST_READ = "approvals.request.read"
WORKFLOW_MANAGE = "approvals.workflow.manage"
DELEGATION_MANAGE = "approvals.delegation.manage"

PERMISSIONS = [
    PermissionDef(TASK_DECIDE, "Decide what waits for one's approval", (Scope.OWN,)),
    PermissionDef(REQUEST_READ, "See requests for approval", (Scope.OWN, Scope.ALL)),
    PermissionDef(WORKFLOW_MANAGE, "Change who approves what"),
    PermissionDef(
        DELEGATION_MANAGE,
        "Let somebody else approve for a while",
        (Scope.OWN, Scope.ALL),
    ),
]
# Any member can be made an approver, so nobody needs a role for their own part.
EVERY_MEMBER = {
    TASK_DECIDE: Scope.OWN,
    REQUEST_READ: Scope.OWN,
    DELEGATION_MANAGE: Scope.OWN,
}

# Who gets a step that has nobody left: this role, then the owner.
FALLBACK_ROLES = ("hr_manager", "tenant_owner")
DEFAULT_REMINDER_HOURS = 24
DEFAULT_ESCALATION_HOURS = 48
MAX_LINE_LEVEL = 3
MAX_STEPS = 10


class ApproverKind(StrEnum):
    LINE_MANAGER = "line_manager"
    DEPARTMENT_HEAD = "department_head"
    ROLE = "role"
    USER = "user"


class EscalateTo(StrEnum):
    ROLE = "role"
    USER = "user"


class StepMode(StrEnum):
    ANY_ONE = "any_one"
    ALL = "all"


class RequestStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    # By the person who asked.
    WITHDRAWN = "withdrawn"
    # By the module that asked.
    CANCELLED = "cancelled"


class TaskStatus(StrEnum):
    OPEN = "open"
    APPROVED = "approved"
    REJECTED = "rejected"
    # Somebody else decided first.
    SKIPPED = "skipped"
    # Waited too long and went to somebody else.
    EXPIRED = "expired"
