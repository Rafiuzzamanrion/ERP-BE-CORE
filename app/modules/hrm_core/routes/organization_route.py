from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, UploadFile, status

from app.core.pagination import paginated
from app.core.responses import ApiResponse, PaginatedResponse
from app.core.types import InputModel
from app.integrations.storage.images import store_image
from app.modules.auth.dependencies.auth_dependency import require_permissions
from app.modules.hrm_core.constants import (
    ORG_MANAGE,
    ORG_READ,
    SENSITIVE_READ,
    OrgKind,
)
from app.modules.hrm_core.dependencies.hrm_dependency import (
    OrganizationServiceDep,
    ReportingServiceDep,
)
from app.modules.hrm_core.schemas.organization_schema import (
    BranchInput,
    BranchPublic,
    CostCentreInput,
    CostCentrePublic,
    DepartmentInput,
    DepartmentNode,
    DepartmentPublic,
    DesignationInput,
    DesignationPublic,
    EntityNumberInput,
    GradeInput,
    GradePublic,
    LegalEntityInput,
    LegalEntityPublic,
    OrgChartNode,
    OrgQuery,
)

router = APIRouter()
can_read = Depends(require_permissions(ORG_READ))
can_manage = Depends(require_permissions(ORG_MANAGE))


@router.get("/org-chart", dependencies=[can_read])
async def get_org_chart(
    service: ReportingServiceDep,
) -> ApiResponse[list[OrgChartNode]]:
    return ApiResponse(data=await service.org_chart())


@router.get("/departments/tree", dependencies=[can_read])
async def get_department_tree(
    service: OrganizationServiceDep,
) -> ApiResponse[list[DepartmentNode]]:
    return ApiResponse(data=await service.department_tree())


@router.put("/legal-entities/{row_id}/logo", dependencies=[can_manage])
async def set_legal_entity_logo(
    row_id: UUID, file: UploadFile, service: OrganizationServiceDep
) -> ApiResponse[LegalEntityPublic]:
    row = await service.set_logo(row_id, await store_image(file, "logos"))
    return ApiResponse(message="Logo saved", data=row)


@router.delete("/legal-entities/{row_id}/logo", dependencies=[can_manage])
async def remove_legal_entity_logo(
    row_id: UUID, service: OrganizationServiceDep
) -> ApiResponse[LegalEntityPublic]:
    row = await service.set_logo(row_id, None)
    return ApiResponse(message="Logo removed", data=row)


@router.post(
    "/legal-entities/{row_id}/clear-number",
    dependencies=[Depends(require_permissions(ORG_MANAGE, SENSITIVE_READ))],
)
async def clear_legal_entity_number(
    row_id: UUID, data: EntityNumberInput, service: OrganizationServiceDep
) -> ApiResponse[LegalEntityPublic]:
    row = await service.clear_number(row_id, data.field)
    return ApiResponse(message="Number cleared", data=row)


def _add_routes[I: InputModel, P](
    kind: OrgKind, path: str, name: str, body: type[I], public: type[P]
) -> None:
    """The same five routes for every kind of record."""
    many = path.replace("-", "_")

    @router.get(f"/{path}", name=f"list_{many}", dependencies=[can_read])
    async def list_rows(
        query: Annotated[OrgQuery, Query()], service: OrganizationServiceDep
    ) -> PaginatedResponse[public]:
        rows, total = await service.list_page(kind, query)
        return paginated(rows, total, query)

    @router.post(
        f"/{path}",
        name=f"create_{kind}",
        status_code=status.HTTP_201_CREATED,
        dependencies=[can_manage],
    )
    async def create(
        data: body, service: OrganizationServiceDep
    ) -> ApiResponse[public]:
        return ApiResponse(
            message=f"{name} created", data=await service.create(kind, data)
        )

    @router.put(f"/{path}/{{row_id}}", name=f"update_{kind}", dependencies=[can_manage])
    async def update(
        row_id: UUID, data: body, service: OrganizationServiceDep
    ) -> ApiResponse[public]:
        row = await service.update(kind, row_id, data)
        return ApiResponse(message=f"{name} updated", data=row)

    @router.post(
        f"/{path}/{{row_id}}/archive", name=f"archive_{kind}", dependencies=[can_manage]
    )
    async def archive(
        row_id: UUID, service: OrganizationServiceDep
    ) -> ApiResponse[public]:
        row = await service.archive(kind, row_id)
        return ApiResponse(message=f"{name} archived", data=row)

    @router.post(
        f"/{path}/{{row_id}}/restore", name=f"restore_{kind}", dependencies=[can_manage]
    )
    async def restore(
        row_id: UUID, service: OrganizationServiceDep
    ) -> ApiResponse[public]:
        row = await service.restore(kind, row_id)
        return ApiResponse(message=f"{name} restored", data=row)


for route in (
    (
        OrgKind.LEGAL_ENTITY,
        "legal-entities",
        "Legal entity",
        LegalEntityInput,
        LegalEntityPublic,
    ),
    (OrgKind.BRANCH, "branches", "Branch", BranchInput, BranchPublic),
    (
        OrgKind.DEPARTMENT,
        "departments",
        "Department",
        DepartmentInput,
        DepartmentPublic,
    ),
    (
        OrgKind.DESIGNATION,
        "designations",
        "Designation",
        DesignationInput,
        DesignationPublic,
    ),
    (OrgKind.GRADE, "grades", "Grade", GradeInput, GradePublic),
    (
        OrgKind.COST_CENTRE,
        "cost-centres",
        "Cost centre",
        CostCentreInput,
        CostCentrePublic,
    ),
):
    _add_routes(*route)
