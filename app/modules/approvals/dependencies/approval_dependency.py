from typing import Annotated

from fastapi import Depends

from app.core.dependencies import DbSession
from app.modules.approvals.services.approval_service import ApprovalService
from app.modules.approvals.services.delegation_service import DelegationService
from app.modules.approvals.services.workflow_presenter import WorkflowPresenter


def _get_approvals(session: DbSession) -> ApprovalService:
    return ApprovalService(session)


def _get_workflows(session: DbSession) -> WorkflowPresenter:
    return WorkflowPresenter(session)


def _get_delegations(session: DbSession) -> DelegationService:
    return DelegationService(session)


ApprovalServiceDep = Annotated[ApprovalService, Depends(_get_approvals)]
WorkflowServiceDep = Annotated[WorkflowPresenter, Depends(_get_workflows)]
DelegationServiceDep = Annotated[DelegationService, Depends(_get_delegations)]
