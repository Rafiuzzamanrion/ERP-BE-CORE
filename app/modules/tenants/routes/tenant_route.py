from fastapi import APIRouter, Depends

from app.core.responses import ApiResponse
from app.modules.auth.dependencies.auth_dependency import (
    CurrentTenant,
    require_permissions,
)
from app.modules.tenants.constants import TENANT_READ
from app.modules.tenants.dependencies.tenant_dependency import TenantServiceDep
from app.modules.tenants.schemas.tenant_schema import TenantDetail

router = APIRouter(prefix="/tenants", tags=["Tenants"])


@router.get("/current", dependencies=[Depends(require_permissions(TENANT_READ))])
async def get_current_tenant(
    service: TenantServiceDep, tenant: CurrentTenant
) -> ApiResponse[TenantDetail]:
    return ApiResponse(data=await service.get_detail(tenant.tenant_id))
