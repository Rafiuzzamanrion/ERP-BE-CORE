from enum import StrEnum

from app.core.permissions import PermissionDef, Scope

USER_READ = "users.user.read"
USER_INVITE = "users.user.invite"
USER_UPDATE = "users.user.update"
USER_DEACTIVATE = "users.user.deactivate"

PERMISSIONS = [
    PermissionDef(USER_READ, "See users", tuple(Scope)),
    PermissionDef(USER_INVITE, "Invite users"),
    PermissionDef(USER_UPDATE, "Edit users", tuple(Scope)),
    PermissionDef(USER_DEACTIVATE, "Deactivate and reactivate users"),
]


class MembershipStatus(StrEnum):
    INVITED = "invited"
    ACTIVE = "active"
    DEACTIVATED = "deactivated"
