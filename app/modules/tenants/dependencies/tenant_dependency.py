from typing import Annotated

from fastapi import Depends

from app.core.dependencies import DbSession
from app.modules.tenants.services.platform_tenant_service import PlatformTenantService
from app.modules.tenants.services.tenant_service import TenantService


def get_tenant_service(session: DbSession) -> TenantService:
    return TenantService(session)


def get_platform_tenant_service(session: DbSession) -> PlatformTenantService:
    return PlatformTenantService(session)


TenantServiceDep = Annotated[TenantService, Depends(get_tenant_service)]
PlatformTenantServiceDep = Annotated[
    PlatformTenantService, Depends(get_platform_tenant_service)
]
