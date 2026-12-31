"""Approvals. No module is needed: without one there is nothing to approve."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status

from app.core.pagination import paginated
from app.core.responses import ApiResponse, PaginatedResponse
from app.modules.approvals.constants import (
    DELEGATION_MANAGE,
    REQUEST_READ,
    TASK_DECIDE,
    WORKFLOW_MANAGE,
)
from app.modules.approvals.dependencies.approval_dependency import (
    ApprovalServiceDep,
    DelegationServiceDep,
    WorkflowServiceDep,
)
from app.modules.approvals.schemas.approval_schema import (
    DecideInput,
    DelegationInput,
    DelegationPublic,
    PeopleQuery,
    PersonName,
    Preview,
    PreviewInput,
    RequestDetail,
    RequestItem,
    RequestQuery,
    SettingsInput,
    SettingsPublic,
    SubjectTypePublic,
    TaskItem,
    TaskQuery,
    WorkflowCreate,
    WorkflowPublic,
    WorkflowUpdate,
)
from app.modules.auth.dependencies.auth_dependency import (
    CurrentTenant,
    require_permissions,
)

router = APIRouter(prefix="/approvals", tags=["Approvals"])
can_decide = Depends(require_permissions(TASK_DECIDE))
can_read = Depends(require_permissions(REQUEST_READ))
can_configure = Depends(require_permissions(WORKFLOW_MANAGE))
can_delegate = Depends(require_permissions(DELEGATION_MANAGE))


@router.get("/tasks", dependencies=[can_decide])
async def list_waiting_for_me(
    query: Annotated[TaskQuery, Query()],
    service: ApprovalServiceDep,
    tenant: CurrentTenant,
) -> PaginatedResponse[TaskItem]:
    rows, total = await service.list_waiting(tenant.user_id, query)
    return paginated(rows, total, query)


@router.get("/tasks/count", dependencies=[can_decide])
async def count_waiting_for_me(
    service: ApprovalServiceDep, tenant: CurrentTenant
) -> ApiResponse[int]:
    return ApiResponse(data=await service.count_waiting(tenant.user_id))


@router.post("/tasks/{task_id}/decide", dependencies=[can_decide])
async def decide(
    task_id: UUID,
    data: DecideInput,
    service: ApprovalServiceDep,
    tenant: CurrentTenant,
) -> ApiResponse[None]:
    await service.decide(task_id, tenant.user_id, data)
    return ApiResponse(message="Approved" if data.approve else "Rejected", data=None)


@router.get("/requests", dependencies=[can_read])
async def list_requests(
    query: Annotated[RequestQuery, Query()],
    service: ApprovalServiceDep,
    tenant: CurrentTenant,
) -> PaginatedResponse[RequestItem]:
    rows, total = await service.list_requests(tenant.user_id, query, tenant.access)
    return paginated(rows, total, query)


@router.get("/requests/{request_id}", dependencies=[can_read])
async def get_request(
    request_id: UUID, service: ApprovalServiceDep, tenant: CurrentTenant
) -> ApiResponse[RequestDetail]:
    return ApiResponse(
        data=await service.detail(request_id, tenant.user_id, tenant.access)
    )


@router.post("/requests/{request_id}/withdraw", dependencies=[can_read])
async def withdraw_request(
    request_id: UUID, service: ApprovalServiceDep, tenant: CurrentTenant
) -> ApiResponse[None]:
    await service.withdraw(request_id, tenant.user_id)
    return ApiResponse(message="Request withdrawn", data=None)


@router.get("/subject-types", dependencies=[can_read])
async def list_subject_types(
    service: WorkflowServiceDep, tenant: CurrentTenant
) -> ApiResponse[list[SubjectTypePublic]]:
    rows = await service.subject_types(tenant.tenant_id)
    return ApiResponse(data=[SubjectTypePublic.model_validate(row) for row in rows])


@router.get("/workflows", dependencies=[can_configure])
async def list_workflows(
    service: WorkflowServiceDep, tenant: CurrentTenant
) -> ApiResponse[list[WorkflowPublic]]:
    return ApiResponse(data=await service.list_all(tenant.tenant_id))


@router.post(
    "/workflows", status_code=status.HTTP_201_CREATED, dependencies=[can_configure]
)
async def create_workflow(
    data: WorkflowCreate, service: WorkflowServiceDep, tenant: CurrentTenant
) -> ApiResponse[WorkflowPublic]:
    row = await service.create(data, tenant.tenant_id)
    return ApiResponse(message="Workflow added", data=row)


@router.post("/workflows/test", dependencies=[can_configure])
async def test_workflow(
    data: PreviewInput, service: ApprovalServiceDep
) -> ApiResponse[Preview]:
    return ApiResponse(data=await service.preview(data))


@router.put("/workflows/{workflow_id}", dependencies=[can_configure])
async def update_workflow(
    workflow_id: UUID, data: WorkflowUpdate, service: WorkflowServiceDep
) -> ApiResponse[WorkflowPublic]:
    row = await service.update(workflow_id, data)
    return ApiResponse(message="Workflow saved", data=row)


@router.get("/settings", dependencies=[can_configure])
async def get_settings(service: WorkflowServiceDep) -> ApiResponse[SettingsPublic]:
    row = await service.workflows.read_settings()
    return ApiResponse(data=SettingsPublic.model_validate(row))


@router.put("/settings", dependencies=[can_configure])
async def update_settings(
    data: SettingsInput, service: WorkflowServiceDep
) -> ApiResponse[SettingsPublic]:
    row = await service.workflows.update_settings(data)
    return ApiResponse(
        message="Settings saved", data=SettingsPublic.model_validate(row)
    )


@router.get("/delegations", dependencies=[can_delegate])
async def list_delegations(
    service: DelegationServiceDep, tenant: CurrentTenant
) -> ApiResponse[list[DelegationPublic]]:
    scope = tenant.scope(DELEGATION_MANAGE)
    return ApiResponse(data=await service.list_current(tenant.user_id, scope))


@router.post(
    "/delegations", status_code=status.HTTP_201_CREATED, dependencies=[can_delegate]
)
async def create_delegation(
    data: DelegationInput, service: DelegationServiceDep, tenant: CurrentTenant
) -> ApiResponse[DelegationPublic]:
    row = await service.create(data, tenant.user_id, tenant.scope(DELEGATION_MANAGE))
    return ApiResponse(message="Delegation added", data=row)


@router.delete("/delegations/{delegation_id}", dependencies=[can_delegate])
async def delete_delegation(
    delegation_id: UUID, service: DelegationServiceDep, tenant: CurrentTenant
) -> ApiResponse[None]:
    await service.delete(delegation_id, tenant.user_id, tenant.scope(DELEGATION_MANAGE))
    return ApiResponse(message="Delegation ended", data=None)


@router.get("/people", dependencies=[can_delegate])
async def search_people(
    query: Annotated[PeopleQuery, Query()], service: DelegationServiceDep
) -> PaginatedResponse[PersonName]:
    rows, total = await service.search_people(query)
    return paginated(rows, total, query)
