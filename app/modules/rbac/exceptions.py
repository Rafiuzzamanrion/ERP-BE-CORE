from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError


class RoleNotFoundError(NotFoundError):
    code = "ROLE_NOT_FOUND"
    message = "Role not found"


class SystemRoleError(ForbiddenError):
    code = "SYSTEM_ROLE_READ_ONLY"
    message = "System roles cannot be changed"


class RoleNameTakenError(ConflictError):
    code = "ROLE_NAME_TAKEN"
    message = "A role with this name already exists"


class RoleInUseError(ConflictError):
    code = "ROLE_IN_USE"
    message = "This role is still assigned to users"


class GrantExceedsOwnError(ForbiddenError):
    code = "GRANT_EXCEEDS_OWN"
    message = "You cannot give permissions that you do not have"


class OwnerOnlyPermissionError(ForbiddenError):
    code = "OWNER_ONLY_PERMISSION"
    message = "Only the owner of the company can have this permission"


class StaffNotFoundError(NotFoundError):
    code = "STAFF_NOT_FOUND"
    message = "This person has no platform role"
