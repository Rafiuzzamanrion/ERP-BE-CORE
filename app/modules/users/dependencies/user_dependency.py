from typing import Annotated

from fastapi import Depends

from app.core.dependencies import DbSession
from app.modules.users.services.membership_service import MembershipService
from app.modules.users.services.user_service import UserService


def get_user_service(session: DbSession) -> UserService:
    return UserService(session)


def get_membership_service(session: DbSession) -> MembershipService:
    return MembershipService(session)


UserServiceDep = Annotated[UserService, Depends(get_user_service)]
MembershipServiceDep = Annotated[MembershipService, Depends(get_membership_service)]
