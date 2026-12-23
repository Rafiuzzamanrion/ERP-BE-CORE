from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.core.pagination import paginated
from app.core.responses import ApiResponse, PaginatedResponse
from app.modules.auth.dependencies.auth_dependency import require_platform_permission
from app.modules.rbac.constants import (
    PLATFORM_MODULE_MANAGE,
    PLATFORM_PLAN_MANAGE,
    PLATFORM_TENANT_MANAGE,
    PLATFORM_TENANT_READ,
)
from app.modules.tenants.dependencies.tenant_dependency import (
    PlatformTenantServiceDep,
    TenantServiceDep,
)
from app.modules.tenants.schemas.tenant_schema import (
    ModuleGrant,
    PlanChange,
    PlanPublic,
    PlanUpdate,
    PlatformTenantDetail,
    TenantCreate,
    TenantListItem,
    TenantListQuery,
    TenantModulePublic,
    TenantPublic,
    TenantSuspend,
)

router = APIRouter(prefix="/platform", tags=["Platform"])
can_read = Depends(require_platform_permission(PLATFORM_TENANT_READ))
can_manage = Depends(require_platform_permission(PLATFORM_TENANT_MANAGE))
can_manage_plans = Depends(require_platform_permission(PLATFORM_PLAN_MANAGE))
can_manage_modules = Depends(require_platform_permission(PLATFORM_MODULE_MANAGE))


@router.get("/plans", dependencies=[can_read])
async def list_plans(service: TenantServiceDep) -> ApiResponse[list[PlanPublic]]:
    plans = await service.list_plans()
    return ApiResponse(data=[PlanPublic.model_validate(plan) for plan in plans])


@router.patch("/plans/{code}", dependencies=[can_manage_plans])
async def update_plan(
    code: str, data: PlanUpdate, service: TenantServiceDep
) -> ApiResponse[PlanPublic]:
    plan = await service.update_plan(code, data)
    return ApiResponse(message="Plan updated", data=PlanPublic.model_validate(plan))


@router.get("/tenants", dependencies=[can_read])
async def list_tenants(
    query: Annotated[TenantListQuery, Query()], service: TenantServiceDep
) -> PaginatedResponse[TenantListItem]:
    tenants, total = await service.list_tenants(query)
    return paginated(tenants, total, query)


@router.post("/tenants", status_code=status.HTTP_201_CREATED, dependencies=[can_manage])
async def create_tenant(
    data: TenantCreate, service: PlatformTenantServiceDep
) -> ApiResponse[TenantPublic]:
    tenant = await service.create(data)
    return ApiResponse(
        message="Company created", data=TenantPublic.model_validate(tenant)
    )


@router.get("/tenants/{tenant_id}", dependencies=[can_read])
async def get_tenant(
    tenant_id: UUID, service: PlatformTenantServiceDep
) -> ApiResponse[PlatformTenantDetail]:
    return ApiResponse(data=await service.get_detail(tenant_id))


@router.put("/tenants/{tenant_id}/plan", dependencies=[can_manage_plans])
async def change_plan(
    tenant_id: UUID, data: PlanChange, service: PlatformTenantServiceDep
) -> ApiResponse[PlatformTenantDetail]:
    detail = await service.change_plan(tenant_id, data.plan_code)
    return ApiResponse(message="Plan changed", data=detail)


@router.post("/tenants/{tenant_id}/suspend", dependencies=[can_manage])
async def suspend_tenant(
    tenant_id: UUID, data: TenantSuspend, service: TenantServiceDep
) -> ApiResponse[TenantPublic]:
    tenant = await service.suspend(tenant_id, data.reason)
    return ApiResponse(
        message="Company suspended", data=TenantPublic.model_validate(tenant)
    )


@router.post("/tenants/{tenant_id}/resume", dependencies=[can_manage])
async def resume_tenant(
    tenant_id: UUID, service: TenantServiceDep
) -> ApiResponse[TenantPublic]:
    tenant = await service.resume(tenant_id)
    return ApiResponse(
        message="Company resumed", data=TenantPublic.model_validate(tenant)
    )


@router.put(
    "/tenants/{tenant_id}/modules/{module_code}", dependencies=[can_manage_modules]
)
async def grant_module(
    tenant_id: UUID, module_code: str, data: ModuleGrant, service: TenantServiceDep
) -> ApiResponse[TenantModulePublic]:
    module = await service.grant_module(tenant_id, module_code, data.valid_until)
    return ApiResponse(
        message="Module granted", data=TenantModulePublic.model_validate(module)
    )


@router.delete(
    "/tenants/{tenant_id}/modules/{module_code}", dependencies=[can_manage_modules]
)
async def revoke_module(
    tenant_id: UUID, module_code: str, service: TenantServiceDep
) -> ApiResponse[TenantModulePublic]:
    module = await service.revoke_module(tenant_id, module_code)
    return ApiResponse(
        message="Module revoked", data=TenantModulePublic.model_validate(module)
    )
