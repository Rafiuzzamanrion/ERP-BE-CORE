from fastapi import APIRouter, Depends, UploadFile

from app.core.responses import ApiResponse
from app.integrations.storage.images import store_image
from app.modules.auth.dependencies.auth_dependency import (
    CurrentTenant,
    require_permissions,
)
from app.modules.tenants.constants import TENANT_READ, TENANT_UPDATE
from app.modules.tenants.dependencies.tenant_dependency import TenantServiceDep
from app.modules.tenants.schemas.tenant_schema import TenantDetail, TenantUpdate

router = APIRouter(prefix="/tenants", tags=["Tenants"])
can_update = Depends(require_permissions(TENANT_UPDATE))


@router.get("/current", dependencies=[Depends(require_permissions(TENANT_READ))])
async def get_current_tenant(
    service: TenantServiceDep, tenant: CurrentTenant
) -> ApiResponse[TenantDetail]:
    return ApiResponse(data=await service.get_detail(tenant.tenant_id))


@router.patch("/current", dependencies=[can_update])
async def update_current_tenant(
    data: TenantUpdate, service: TenantServiceDep, tenant: CurrentTenant
) -> ApiResponse[TenantDetail]:
    detail = await service.update(tenant.tenant_id, data)
    return ApiResponse(message="Company updated", data=detail)


@router.put("/current/logo", dependencies=[can_update])
async def set_logo(
    file: UploadFile, service: TenantServiceDep, tenant: CurrentTenant
) -> ApiResponse[TenantDetail]:
    image = await store_image(file, "logos")
    detail = await service.set_logo(tenant.tenant_id, image)
    return ApiResponse(message="Logo saved", data=detail)


@router.delete("/current/logo", dependencies=[can_update])
async def remove_logo(
    service: TenantServiceDep, tenant: CurrentTenant
) -> ApiResponse[TenantDetail]:
    detail = await service.set_logo(tenant.tenant_id, None)
    return ApiResponse(message="Logo removed", data=detail)
