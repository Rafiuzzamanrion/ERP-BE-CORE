from fastapi import APIRouter, Depends, Query

from app.core.deps import get_current_user
from app.core.http_status import HttpStatus
from app.infrastructure.mongo.client import get_db
from app.modules.sales.schemas.sale_schemas import CreateSaleRequest
from app.modules.sales.services import sale_service
from app.schemas.response import ApiResponse

router = APIRouter(prefix="/sales")


@router.post("")
async def create_sale(
    data: CreateSaleRequest,
    db=Depends(get_db),
    user: dict = Depends(get_current_user),
):
    sale = await sale_service.create_sale(db, data.model_dump(), user["id"])
    return ApiResponse.success(
        "Sale completed successfully", sale, status_code=HttpStatus.CREATED
    )


@router.get("")
async def get_sales(
    search: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=10, ge=1, le=100),
    sort: str = Query(default="-createdAt"),
    db=Depends(get_db),
    _user: dict = Depends(get_current_user),
):
    items, meta = await sale_service.get_sales(
        db, search=search, page=page, limit=limit, sort=sort
    )
    return ApiResponse.success("Sales retrieved successfully", items, meta)


@router.get("/{sale_id}")
async def get_sale(
    sale_id: str, db=Depends(get_db), _user: dict = Depends(get_current_user)
):
    sale = await sale_service.get_sale_by_id(db, sale_id)
    return ApiResponse.success("Sale retrieved successfully", sale)
