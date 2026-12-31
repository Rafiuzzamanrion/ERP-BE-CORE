class AppException(Exception):
    """An expected error. `code` is stable, so clients can act on it."""

    status_code = 400
    code = "BAD_REQUEST"
    message = "The request could not be processed"

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        errors: list[dict] | None = None,
        headers: dict[str, str] | None = None,
    ):
        self.message = message or self.message
        self.code = code or self.code
        self.errors = errors
        self.headers = headers
        super().__init__(self.message)


class UnauthorizedError(AppException):
    status_code = 401
    code = "UNAUTHORIZED"
    message = "Sign in to continue"


class ForbiddenError(AppException):
    status_code = 403
    code = "FORBIDDEN"
    message = "You do not have permission to do this"


class NotFoundError(AppException):
    status_code = 404
    code = "NOT_FOUND"
    message = "Not found"


class ConflictError(AppException):
    status_code = 409
    code = "CONFLICT"
    message = "This conflicts with existing data"


class RateLimitedError(AppException):
    status_code = 429
    code = "RATE_LIMITED"
    message = "Too many requests. Please try again later."


class FieldsError(AppException):
    """The same shape as a refused request body, for checks that need the database."""

    status_code = 422
    code = "VALIDATION_ERROR"
    message = "Validation failed"

    def __init__(self, errors: dict[str, str]):
        super().__init__(errors=[{"field": k, "message": v} for k, v in errors.items()])
