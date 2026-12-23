from typing import Annotated

from fastapi import Depends

from app.core.dependencies import DbSession
from app.modules.rbac.services.rbac_service import RbacService
from app.modules.rbac.services.staff_service import StaffService


def get_rbac_service(session: DbSession) -> RbacService:
    return RbacService(session)


def get_staff_service(session: DbSession) -> StaffService:
    return StaffService(session)


RbacServiceDep = Annotated[RbacService, Depends(get_rbac_service)]
StaffServiceDep = Annotated[StaffService, Depends(get_staff_service)]
