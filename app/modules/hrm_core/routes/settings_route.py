from uuid import UUID

from fastapi import APIRouter, Depends, status

from app.core.responses import ApiResponse
from app.modules.auth.dependencies.auth_dependency import require_permissions
from app.modules.hrm_core.constants import (
    DOCUMENT_READ,
    EMPLOYEE_READ,
    SETTINGS_MANAGE,
)
from app.modules.hrm_core.dependencies.hrm_dependency import HrmSettingsServiceDep
from app.modules.hrm_core.schemas.settings_schema import (
    CustomFieldCreate,
    CustomFieldPublic,
    CustomFieldUpdate,
    DocumentTypeInput,
    DocumentTypePublic,
    HrmSettingsInput,
    HrmSettingsPublic,
)

router = APIRouter()
can_manage = Depends(require_permissions(SETTINGS_MANAGE))


@router.get("/settings", dependencies=[can_manage])
async def get_settings(
    service: HrmSettingsServiceDep,
) -> ApiResponse[HrmSettingsPublic]:
    return ApiResponse(data=await service.read())


@router.put("/settings", dependencies=[can_manage])
async def update_settings(
    data: HrmSettingsInput, service: HrmSettingsServiceDep
) -> ApiResponse[HrmSettingsPublic]:
    return ApiResponse(message="Settings saved", data=await service.update(data))


@router.get(
    "/custom-fields", dependencies=[Depends(require_permissions(EMPLOYEE_READ))]
)
async def list_custom_fields(
    service: HrmSettingsServiceDep,
) -> ApiResponse[list[CustomFieldPublic]]:
    """Archived ones as well: a profile may still hold their values."""
    rows = await service.list_fields()
    return ApiResponse(data=[CustomFieldPublic.model_validate(row) for row in rows])


@router.post(
    "/custom-fields", status_code=status.HTTP_201_CREATED, dependencies=[can_manage]
)
async def create_custom_field(
    data: CustomFieldCreate, service: HrmSettingsServiceDep
) -> ApiResponse[CustomFieldPublic]:
    row = await service.create_field(data)
    return ApiResponse(
        message="Field created", data=CustomFieldPublic.model_validate(row)
    )


@router.put("/custom-fields/{field_id}", dependencies=[can_manage])
async def update_custom_field(
    field_id: UUID, data: CustomFieldUpdate, service: HrmSettingsServiceDep
) -> ApiResponse[CustomFieldPublic]:
    row = await service.update_field(field_id, data)
    return ApiResponse(
        message="Field updated", data=CustomFieldPublic.model_validate(row)
    )


@router.post("/custom-fields/{field_id}/archive", dependencies=[can_manage])
async def archive_custom_field(
    field_id: UUID, service: HrmSettingsServiceDep
) -> ApiResponse[CustomFieldPublic]:
    row = await service.archive_field(field_id, restore=False)
    return ApiResponse(
        message="Field archived", data=CustomFieldPublic.model_validate(row)
    )


@router.post("/custom-fields/{field_id}/restore", dependencies=[can_manage])
async def restore_custom_field(
    field_id: UUID, service: HrmSettingsServiceDep
) -> ApiResponse[CustomFieldPublic]:
    row = await service.archive_field(field_id, restore=True)
    return ApiResponse(
        message="Field restored", data=CustomFieldPublic.model_validate(row)
    )


@router.get(
    "/document-types", dependencies=[Depends(require_permissions(DOCUMENT_READ))]
)
async def list_document_types(
    service: HrmSettingsServiceDep,
) -> ApiResponse[list[DocumentTypePublic]]:
    rows = await service.list_types()
    return ApiResponse(data=[DocumentTypePublic.model_validate(row) for row in rows])


@router.post(
    "/document-types", status_code=status.HTTP_201_CREATED, dependencies=[can_manage]
)
async def create_document_type(
    data: DocumentTypeInput, service: HrmSettingsServiceDep
) -> ApiResponse[DocumentTypePublic]:
    row = await service.create_type(data)
    return ApiResponse(
        message="Document type created", data=DocumentTypePublic.model_validate(row)
    )


@router.put("/document-types/{type_id}", dependencies=[can_manage])
async def update_document_type(
    type_id: UUID, data: DocumentTypeInput, service: HrmSettingsServiceDep
) -> ApiResponse[DocumentTypePublic]:
    row = await service.update_type(type_id, data)
    return ApiResponse(
        message="Document type updated", data=DocumentTypePublic.model_validate(row)
    )


@router.post("/document-types/{type_id}/archive", dependencies=[can_manage])
async def archive_document_type(
    type_id: UUID, service: HrmSettingsServiceDep
) -> ApiResponse[DocumentTypePublic]:
    row = await service.archive_type(type_id, restore=False)
    return ApiResponse(
        message="Document type archived", data=DocumentTypePublic.model_validate(row)
    )


@router.post("/document-types/{type_id}/restore", dependencies=[can_manage])
async def restore_document_type(
    type_id: UUID, service: HrmSettingsServiceDep
) -> ApiResponse[DocumentTypePublic]:
    row = await service.archive_type(type_id, restore=True)
    return ApiResponse(
        message="Document type restored", data=DocumentTypePublic.model_validate(row)
    )
