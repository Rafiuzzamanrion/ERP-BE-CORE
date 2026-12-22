from typing import Annotated

from fastapi import Depends

from app.core.dependencies import DbSession
from app.modules.rbac.services.rbac_service import RbacService


def get_rbac_service(session: DbSession) -> RbacService:
    return RbacService(session)


RbacServiceDep = Annotated[RbacService, Depends(get_rbac_service)]
