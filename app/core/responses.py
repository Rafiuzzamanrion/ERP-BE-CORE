from pydantic import BaseModel


class FieldError(BaseModel):
    field: str
    message: str


class PageMeta(BaseModel):
    page: int
    limit: int
    total: int
    total_pages: int


class ApiResponse[T](BaseModel):
    success: bool = True
    message: str = "Success"
    data: T


class PaginatedResponse[T](BaseModel):
    success: bool = True
    message: str = "Success"
    data: list[T]
    meta: PageMeta


class ErrorResponse(BaseModel):
    success: bool = False
    message: str
    code: str
    errors: list[FieldError] | None = None
    request_id: str
