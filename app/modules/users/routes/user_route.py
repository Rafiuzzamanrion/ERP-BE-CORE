from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, UploadFile, status

from app.core.pagination import paginated
from app.core.rate_limiter import rate_limit
from app.core.responses import ApiResponse, PaginatedResponse
from app.integrations.storage.images import store_image
from app.modules.auth.dependencies.auth_dependency import (
    CurrentTenant,
    CurrentUser,
    require_permissions,
)
from app.modules.rbac.constants import ROLE_ASSIGN
from app.modules.users.constants import (
    USER_DEACTIVATE,
    USER_INVITE,
    USER_READ,
    USER_UPDATE,
)
from app.modules.users.dependencies.user_dependency import (
    MembershipServiceDep,
    UserServiceDep,
)
from app.modules.users.schemas.user_schema import (
    MemberPublic,
    MembershipRolesUpdate,
    MembershipUpdate,
    ProfilePublic,
    ProfileUpdate,
    UserInvite,
    UserListQuery,
)

router = APIRouter(prefix="/users", tags=["Users"])


@router.patch("/me")
async def update_my_profile(
    data: ProfileUpdate, service: UserServiceDep, user: CurrentUser
) -> ApiResponse[ProfilePublic]:
    updated = await service.update_profile(user.user_id, data)
    return ApiResponse(
        message="Profile updated", data=ProfilePublic.model_validate(updated)
    )


@router.put("/me/avatar", dependencies=[Depends(rate_limit("avatar", 20, 60 * 60))])
async def set_my_avatar(
    file: UploadFile, service: UserServiceDep, user: CurrentUser
) -> ApiResponse[ProfilePublic]:
    updated = await service.set_avatar(user.user_id, await store_image(file, "avatars"))
    return ApiResponse(
        message="Picture saved", data=ProfilePublic.model_validate(updated)
    )


@router.delete("/me/avatar")
async def remove_my_avatar(
    service: UserServiceDep, user: CurrentUser
) -> ApiResponse[ProfilePublic]:
    updated = await service.set_avatar(user.user_id, None)
    return ApiResponse(
        message="Picture removed", data=ProfilePublic.model_validate(updated)
    )


@router.get("", dependencies=[Depends(require_permissions(USER_READ))])
async def list_users(
    query: Annotated[UserListQuery, Query()],
    service: MembershipServiceDep,
    tenant: CurrentTenant,
) -> PaginatedResponse[MemberPublic]:
    members, total = await service.list_members(
        query, tenant.user_id, tenant.scope(USER_READ)
    )
    return paginated(members, total, query)


@router.post(
    "/invite",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permissions(USER_INVITE))],
)
async def invite_user(
    data: UserInvite, service: MembershipServiceDep, tenant: CurrentTenant
) -> ApiResponse[MemberPublic]:
    member = await service.invite(data, tenant.access)
    return ApiResponse(message="Invitation sent", data=member)


@router.get("/{membership_id}", dependencies=[Depends(require_permissions(USER_READ))])
async def get_user(
    membership_id: UUID, service: MembershipServiceDep, tenant: CurrentTenant
) -> ApiResponse[MemberPublic]:
    return ApiResponse(
        data=await service.get_member(
            membership_id, tenant.user_id, tenant.scope(USER_READ)
        )
    )


@router.patch(
    "/{membership_id}", dependencies=[Depends(require_permissions(USER_UPDATE))]
)
async def update_user(
    membership_id: UUID,
    data: MembershipUpdate,
    service: MembershipServiceDep,
    tenant: CurrentTenant,
) -> ApiResponse[MemberPublic]:
    member = await service.update(
        membership_id, data, tenant.user_id, tenant.scope(USER_UPDATE)
    )
    return ApiResponse(message="User updated", data=member)


@router.put(
    "/{membership_id}/roles", dependencies=[Depends(require_permissions(ROLE_ASSIGN))]
)
async def set_user_roles(
    membership_id: UUID,
    data: MembershipRolesUpdate,
    service: MembershipServiceDep,
    tenant: CurrentTenant,
) -> ApiResponse[MemberPublic]:
    member = await service.set_roles(membership_id, data.role_ids, tenant.access)
    return ApiResponse(message="Roles updated", data=member)


@router.post(
    "/{membership_id}/resend-invite",
    dependencies=[Depends(require_permissions(USER_INVITE))],
)
async def resend_invite(
    membership_id: UUID, service: MembershipServiceDep
) -> ApiResponse[None]:
    await service.resend_invite(membership_id)
    return ApiResponse(message="Invitation sent again", data=None)


@router.post(
    "/{membership_id}/cancel-invite",
    dependencies=[Depends(require_permissions(USER_INVITE))],
)
async def cancel_invite(
    membership_id: UUID, service: MembershipServiceDep
) -> ApiResponse[MemberPublic]:
    member = await service.cancel_invite(membership_id)
    return ApiResponse(message="Invitation cancelled", data=member)


@router.post(
    "/{membership_id}/deactivate",
    dependencies=[Depends(require_permissions(USER_DEACTIVATE))],
)
async def deactivate_user(
    membership_id: UUID, service: MembershipServiceDep, tenant: CurrentTenant
) -> ApiResponse[MemberPublic]:
    member = await service.deactivate(membership_id, tenant.user_id)
    return ApiResponse(message="User deactivated", data=member)


@router.post(
    "/{membership_id}/reactivate",
    dependencies=[Depends(require_permissions(USER_DEACTIVATE))],
)
async def reactivate_user(
    membership_id: UUID, service: MembershipServiceDep
) -> ApiResponse[MemberPublic]:
    member = await service.reactivate(membership_id)
    return ApiResponse(message="User reactivated", data=member)
