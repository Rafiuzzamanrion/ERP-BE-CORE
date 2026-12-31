from fastapi import APIRouter

from app.modules.approvals.routes.approval_route import router as approval_router
from app.modules.audit.routes.audit_route import router as audit_router
from app.modules.auth.routes.auth_route import router as auth_router
from app.modules.hrm_core.routes.hrm_route import router as hrm_router
from app.modules.notifications.routes.notification_route import (
    router as notification_router,
)
from app.modules.notifications.routes.platform_notification_route import (
    router as platform_notification_router,
)
from app.modules.rbac.routes.role_route import router as role_router
from app.modules.rbac.routes.staff_route import router as staff_router
from app.modules.tenants.routes.platform_tenant_route import (
    router as platform_tenant_router,
)
from app.modules.tenants.routes.tenant_route import router as tenant_router
from app.modules.users.routes.user_route import router as user_router

router = APIRouter(prefix="/api/v1")
router.include_router(auth_router)
router.include_router(user_router)
router.include_router(role_router)
router.include_router(tenant_router)
router.include_router(notification_router)
router.include_router(platform_notification_router)
router.include_router(audit_router)
router.include_router(approval_router)
router.include_router(platform_tenant_router)
router.include_router(staff_router)
router.include_router(hrm_router)
