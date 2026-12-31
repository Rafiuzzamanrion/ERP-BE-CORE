from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Form, UploadFile, status
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError

from app.core.responses import ApiResponse
from app.modules.auth.dependencies.auth_dependency import require_permissions
from app.modules.hrm_core.constants import (
    DOCUMENT_MANAGE,
    DOCUMENT_READ,
    SENSITIVE_READ,
)
from app.modules.hrm_core.dependencies.hrm_dependency import (
    DocumentServiceDep,
    EmployeeOfDocuments,
    EmployeeServiceDep,
    VisibleDocument,
)
from app.modules.hrm_core.schemas.common_schema import Revealed, State
from app.modules.hrm_core.schemas.document_schema import (
    DocumentInput,
    DocumentPublic,
    LinkInput,
    SignedLink,
)

router = APIRouter()
can_read = Depends(require_permissions(DOCUMENT_READ))
can_manage = Depends(require_permissions(DOCUMENT_READ, DOCUMENT_MANAGE))


def _details(
    document_type_id: Annotated[UUID, Form()],
    title: Annotated[str, Form()],
    number: Annotated[str | None, Form()] = None,
    issued_on: Annotated[date | None, Form()] = None,
    expires_on: Annotated[date | None, Form()] = None,
) -> DocumentInput:
    try:
        return DocumentInput(
            document_type_id=document_type_id,
            title=title.strip(),
            number=number,
            issued_on=issued_on,
            expires_on=expires_on,
        )
    except ValidationError as exc:
        errors = [{**error, "loc": ("body", *error["loc"])} for error in exc.errors()]
        raise RequestValidationError(errors) from None


Details = Annotated[DocumentInput, Depends(_details)]


@router.get("/employees/{employee_id}/documents", dependencies=[can_read])
async def list_documents(
    employee: EmployeeOfDocuments, service: DocumentServiceDep, state: State = "active"
) -> ApiResponse[list[DocumentPublic]]:
    return ApiResponse(data=await service.list_for(employee, state))


@router.post(
    "/employees/{employee_id}/documents",
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_manage],
)
async def add_document(
    file: UploadFile,
    data: Details,
    employee: EmployeeOfDocuments,
    service: DocumentServiceDep,
) -> ApiResponse[DocumentPublic]:
    document = await service.create(employee, data, file)
    return ApiResponse(message="Document added", data=document)


@router.get("/documents/{document_id}/versions", dependencies=[can_read])
async def list_versions(
    document: VisibleDocument, service: DocumentServiceDep
) -> ApiResponse[list[DocumentPublic]]:
    return ApiResponse(data=await service.versions(document))


@router.post("/documents/{document_id}/link", dependencies=[can_read])
async def get_link(
    data: LinkInput, document: VisibleDocument, service: DocumentServiceDep
) -> ApiResponse[SignedLink]:
    """A link that works for five minutes. Each one is an entry in the audit log."""
    return ApiResponse(data=await service.link(document, data.use))


@router.post(
    "/documents/{document_id}/reveal",
    dependencies=[Depends(require_permissions(DOCUMENT_READ, SENSITIVE_READ))],
)
async def reveal_document_number(
    document: VisibleDocument, service: DocumentServiceDep
) -> ApiResponse[Revealed]:
    return ApiResponse(data=Revealed(value=await service.reveal(document)))


@router.post(
    "/documents/{document_id}/clear-number",
    dependencies=[
        Depends(require_permissions(DOCUMENT_READ, DOCUMENT_MANAGE, SENSITIVE_READ))
    ],
)
async def clear_document_number(
    document: VisibleDocument, service: DocumentServiceDep
) -> ApiResponse[DocumentPublic]:
    row = await service.clear_number(document)
    return ApiResponse(message="Number cleared", data=row)


@router.post(
    "/documents/{document_id}/replace",
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_manage],
)
async def replace_document(
    file: UploadFile,
    data: Details,
    document: VisibleDocument,
    service: DocumentServiceDep,
    employees: EmployeeServiceDep,
) -> ApiResponse[DocumentPublic]:
    employee = await employees.employees.get(document.employee_id)
    new = await service.replace(employee, document, data, file)
    return ApiResponse(message="Document replaced", data=new)


@router.post("/documents/{document_id}/archive", dependencies=[can_manage])
async def archive_document(
    document: VisibleDocument, service: DocumentServiceDep
) -> ApiResponse[DocumentPublic]:
    row = await service.set_archived(document, is_archived=True)
    return ApiResponse(message="Document archived", data=row)


@router.post("/documents/{document_id}/restore", dependencies=[can_manage])
async def restore_document(
    document: VisibleDocument, service: DocumentServiceDep
) -> ApiResponse[DocumentPublic]:
    row = await service.set_archived(document, is_archived=False)
    return ApiResponse(message="Document restored", data=row)
