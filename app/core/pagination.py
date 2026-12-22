from math import ceil

from pydantic import Field

from app.core.responses import PageMeta, PaginatedResponse
from app.core.types import InputModel


class ListQuery(InputModel):
    page: int = Field(1, ge=1)
    limit: int = Field(20, ge=1, le=100)

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.limit


def paginated[T](items: list[T], total: int, query: ListQuery) -> PaginatedResponse[T]:
    return PaginatedResponse(
        data=items,
        meta=PageMeta(
            page=query.page,
            limit=query.limit,
            total=total,
            total_pages=ceil(total / query.limit),
        ),
    )
