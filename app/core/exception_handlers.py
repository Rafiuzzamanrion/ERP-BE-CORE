from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException

from app.core.context import get_context
from app.core.exceptions import AppException
from app.core.logger import create_logger
from app.core.responses import ErrorResponse

logger = create_logger(__name__)


def error_response(
    status_code: int,
    code: str,
    message: str,
    errors: list[dict] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body = ErrorResponse(
        message=message,
        code=code,
        errors=errors,
        request_id=get_context().request_id,
    )
    return JSONResponse(
        body.model_dump(exclude_none=True), status_code=status_code, headers=headers
    )


async def handle_app_exception(_request: Request, exc: AppException) -> JSONResponse:
    logger.info("app_exception", code=exc.code, status=exc.status_code)
    return error_response(
        exc.status_code, exc.code, exc.message, exc.errors, exc.headers
    )


async def handle_validation_error(
    _request: Request, exc: RequestValidationError
) -> JSONResponse:
    errors = [
        {
            # Drop the leading "body" / "query" so clients can match form fields.
            "field": ".".join(str(part) for part in error["loc"][1:]),
            "message": error["msg"].removeprefix("Value error, "),
        }
        for error in exc.errors()
    ]
    return error_response(422, "VALIDATION_ERROR", "Validation failed", errors)


async def handle_http_exception(_request: Request, exc: HTTPException) -> JSONResponse:
    code = HTTPStatus(exc.status_code).name
    return error_response(exc.status_code, code, str(exc.detail), headers=exc.headers)


async def handle_integrity_error(
    _request: Request, exc: IntegrityError
) -> JSONResponse:
    # Two requests raced past the same check. The database refused the second.
    # Only the error class is logged: the message holds the row's values.
    logger.warning("integrity_error", error=type(exc.orig).__name__)
    return error_response(409, "CONFLICT", "This conflicts with existing data")


async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
    logger.error("unhandled_exception", exc_info=exc)
    return error_response(500, "INTERNAL_ERROR", "Internal server error")


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppException, handle_app_exception)
    app.add_exception_handler(RequestValidationError, handle_validation_error)
    app.add_exception_handler(HTTPException, handle_http_exception)
    app.add_exception_handler(IntegrityError, handle_integrity_error)
    app.add_exception_handler(Exception, handle_unexpected_error)
