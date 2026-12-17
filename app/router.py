from fastapi import APIRouter

from app.core.config import settings
from app.schemas.response import ApiResponse

router = APIRouter()


@router.get("/health", tags=["Health"])
async def health():
    return ApiResponse.success(
        message="Server is running",
        data={"status": "ok", "environment": settings.NODE_ENV},
    )
