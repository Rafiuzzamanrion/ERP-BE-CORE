"""Everything of HRM. A company without the module gets nowhere below /hrm."""

from fastapi import APIRouter, Depends

from app.modules.auth.dependencies.auth_dependency import require_module
from app.modules.hrm_core.constants import MODULE
from app.modules.hrm_core.routes.document_route import router as document_router
from app.modules.hrm_core.routes.employee_route import router as employee_router
from app.modules.hrm_core.routes.import_route import router as import_router
from app.modules.hrm_core.routes.lifecycle_route import router as lifecycle_router
from app.modules.hrm_core.routes.organization_route import router as organization_router
from app.modules.hrm_core.routes.settings_route import router as settings_router

router = APIRouter(
    prefix="/hrm", tags=["HRM"], dependencies=[Depends(require_module(MODULE))]
)
router.include_router(organization_router)
router.include_router(employee_router)
router.include_router(document_router)
router.include_router(lifecycle_router)
router.include_router(import_router)
router.include_router(settings_router)
