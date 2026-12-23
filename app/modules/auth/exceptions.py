from app.core.exceptions import (
    AppException,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)


class InvalidCredentialsError(UnauthorizedError):
    code = "INVALID_CREDENTIALS"
    message = "The email, phone number or password is not correct"


class InvalidCurrentPasswordError(AppException):
    # Not 401: clients take that for an ended session.
    code = "INVALID_CURRENT_PASSWORD"
    message = "The current password is not correct"


class SessionNotFoundError(NotFoundError):
    code = "SESSION_NOT_FOUND"
    message = "This session has already ended"


class InvalidTokenError(UnauthorizedError):
    code = "INVALID_TOKEN"
    message = "Your session is not valid. Sign in again."


class TokenExpiredError(UnauthorizedError):
    code = "TOKEN_EXPIRED"
    message = "Your session has expired"


class InvalidRefreshTokenError(UnauthorizedError):
    code = "INVALID_REFRESH_TOKEN"
    message = "Your session has ended. Sign in again."


class RefreshTokenReusedError(UnauthorizedError):
    code = "REFRESH_TOKEN_REUSED"
    message = "This session was closed for your safety. Sign in again."


class InvalidCodeError(UnauthorizedError):
    code = "INVALID_CODE"
    message = "The code is not correct"


class CodeExpiredError(UnauthorizedError):
    code = "CODE_EXPIRED"
    message = "The code has expired. Sign in again."


class CodeLockedError(UnauthorizedError):
    code = "CODE_LOCKED"
    message = "Too many wrong codes. Sign in again."


class TwoFactorRequiredError(ForbiddenError):
    code = "TWO_FACTOR_REQUIRED"
    message = "Your role needs two-step sign-in. Sign in again."


class NotAMemberError(ForbiddenError):
    code = "NOT_A_MEMBER"
    message = "You do not have access to this company"


class NoTenantError(ForbiddenError):
    code = "NO_TENANT"
    message = "Choose a company first"


class InvalidLinkError(AppException):
    code = "INVALID_LINK"
    message = "This link is not valid or has expired"


class PasswordRequiredError(AppException):
    code = "PASSWORD_REQUIRED"
    message = "Choose a password to finish"


class GoogleDisabledError(NotFoundError):
    code = "GOOGLE_SIGN_IN_DISABLED"
    message = "Google sign-in is not available"


class GoogleNotImplementedError(AppException):
    status_code = 501
    code = "NOT_IMPLEMENTED"
    message = "Google sign-in is not built yet"
