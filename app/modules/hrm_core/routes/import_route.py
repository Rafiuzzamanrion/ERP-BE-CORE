from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, UploadFile, status
from fastapi.responses import StreamingResponse

from app.core.excel import xlsx_response
from app.core.pagination import ListQuery, paginated
from app.core.responses import ApiResponse, PaginatedResponse
from app.modules.auth.dependencies.auth_dependency import (
    CurrentTenant,
    require_permissions,
)
from app.modules.hrm_core.constants import EMPLOYEE_IMPORT
from app.modules.hrm_core.dependencies.hrm_dependency import ImportServiceDep
from app.modules.hrm_core.schemas.import_schema import (
    ImportPublic,
    ImportRow,
    ImportRowsQuery,
)

router = APIRouter(
    prefix="/imports", dependencies=[Depends(require_permissions(EMPLOYEE_IMPORT))]
)


@router.get("/template")
async def download_template(service: ImportServiceDep) -> StreamingResponse:
    """An Excel file with the codes and custom fields of the company."""
    return xlsx_response(await service.template(), "employees-template")


@router.get("")
async def list_imports(
    query: Annotated[ListQuery, Query()], service: ImportServiceDep
) -> PaginatedResponse[ImportPublic]:
    rows, total = await service.list_page(query)
    return paginated(rows, total, query)


@router.post("", status_code=status.HTTP_201_CREATED)
async def upload_file(
    file: UploadFile, service: ImportServiceDep
) -> ApiResponse[ImportPublic]:
    """Checks every row. Nobody is added yet."""
    return ApiResponse(message="File checked", data=await service.upload(file))


@router.get("/{import_id}")
async def read_import(
    import_id: UUID, service: ImportServiceDep
) -> ApiResponse[ImportPublic]:
    return ApiResponse(data=await service.read(import_id))


@router.get("/{import_id}/rows")
async def list_rows_with_messages(
    import_id: UUID,
    query: Annotated[ImportRowsQuery, Query()],
    service: ImportServiceDep,
) -> PaginatedResponse[ImportRow]:
    rows, total = await service.rows(import_id, query)
    return paginated(rows, total, query)


@router.get("/{import_id}/errors")
async def download_errors(
    import_id: UUID, service: ImportServiceDep, tenant: CurrentTenant
) -> StreamingResponse:
    """The rows with errors, with a column that says what is wrong."""
    file = await service.error_file(import_id, tenant.access)
    return xlsx_response(file, "employees-errors")


@router.post("/{import_id}/check")
async def check_again(
    import_id: UUID, service: ImportServiceDep
) -> ApiResponse[ImportPublic]:
    return ApiResponse(
        message="File checked", data=await service.check_again(import_id)
    )


@router.post("/{import_id}/start", status_code=status.HTTP_202_ACCEPTED)
async def start_import(
    import_id: UUID, service: ImportServiceDep
) -> ApiResponse[ImportPublic]:
    """Adds all valid rows, or none. The check must be younger than 30 minutes."""
    return ApiResponse(message="Import started", data=await service.start(import_id))
