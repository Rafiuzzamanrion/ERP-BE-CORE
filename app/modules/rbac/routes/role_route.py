from uuid import UUID

from fastapi import APIRouter, Depends, status

from app.core.responses import ApiResponse
from app.modules.auth.dependencies.auth_dependency import (
    CurrentTenant,
    require_permissions,
)
from app.modules.rbac.constants import PERMISSIONS, ROLE_MANAGE, ROLE_READ
from app.modules.rbac.dependencies.rbac_dependency import RbacServiceDep
from app.modules.rbac.schemas.role_schema import (
    PermissionPublic,
    RoleCreate,
    RolePublic,
    RoleUpdate,
)

router = APIRouter(tags=["Roles"])
can_read = Depends(require_permissions(ROLE_READ))
can_manage = Depends(require_permissions(ROLE_MANAGE))


@router.get("/permissions", dependencies=[can_read])
async def list_permissions() -> ApiResponse[list[PermissionPublic]]:
    return ApiResponse(
        data=[
            PermissionPublic(
                code=permission.code,
                module=permission.module,
                description=permission.description,
                scopes=list(permission.scopes),
            )
            for permission in PERMISSIONS.values()
        ]
    )


@router.get("/roles", dependencies=[can_read])
async def list_roles(service: RbacServiceDep) -> ApiResponse[list[RolePublic]]:
    roles = await service.list_roles()
    return ApiResponse(data=[RolePublic.model_validate(role) for role in roles])


@router.post("/roles", status_code=status.HTTP_201_CREATED, dependencies=[can_manage])
async def create_role(
    data: RoleCreate, service: RbacServiceDep, tenant: CurrentTenant
) -> ApiResponse[RolePublic]:
    role = await service.create_role(data, tenant.access)
    return ApiResponse(message="Role created", data=RolePublic.model_validate(role))


@router.get("/roles/{role_id}", dependencies=[can_read])
async def get_role(role_id: UUID, service: RbacServiceDep) -> ApiResponse[RolePublic]:
    return ApiResponse(data=RolePublic.model_validate(await service.get_role(role_id)))


@router.patch("/roles/{role_id}", dependencies=[can_manage])
async def update_role(
    role_id: UUID, data: RoleUpdate, service: RbacServiceDep, tenant: CurrentTenant
) -> ApiResponse[RolePublic]:
    role = await service.update_role(role_id, data, tenant.access)
    return ApiResponse(message="Role updated", data=RolePublic.model_validate(role))


@router.delete("/roles/{role_id}", dependencies=[can_manage])
async def delete_role(
    role_id: UUID, service: RbacServiceDep, tenant: CurrentTenant
) -> ApiResponse[None]:
    await service.delete_role(role_id, tenant.access)
    return ApiResponse(message="Role deleted", data=None)
