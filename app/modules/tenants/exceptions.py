from app.core.exceptions import (
    AppException,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)


class TenantNotFoundError(NotFoundError):
    code = "TENANT_NOT_FOUND"
    message = "Company not found"


class PlanNotFoundError(NotFoundError):
    code = "PLAN_NOT_FOUND"
    message = "Plan not found"


class PlanUnchangedError(ConflictError):
    code = "PLAN_UNCHANGED"
    message = "The company already has this plan"


class UnknownModuleError(NotFoundError):
    code = "UNKNOWN_MODULE"
    message = "This module does not exist"


class TenantSuspendedError(ForbiddenError):
    code = "TENANT_SUSPENDED"
    message = "This company's account is suspended"


class TenantStatusError(ConflictError):
    code = "TENANT_STATUS_UNCHANGED"
    message = "The company already has this status"


class ModuleNotEnabledError(ForbiddenError):
    code = "MODULE_NOT_ENABLED"
    message = "Your plan does not include this module"


class ModuleEndDateError(AppException):
    code = "INVALID_END_DATE"
    message = "The end date must be in the future"
