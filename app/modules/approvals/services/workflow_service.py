from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import transaction
from app.core.exceptions import FieldsError, NotFoundError
from app.modules.approvals import registry
from app.modules.approvals.constants import StepMode
from app.modules.approvals.exceptions import DefaultWorkflowError
from app.modules.approvals.models.approval_model import (
    ApprovalSettings,
    ApprovalWorkflow,
    WorkflowStep,
)
from app.modules.approvals.repositories.approval_repository import (
    SettingsRepository,
    WorkflowRepository,
)
from app.modules.approvals.schemas.approval_schema import (
    SettingsInput,
    StepInput,
    WorkflowCreate,
    WorkflowUpdate,
)
from app.modules.audit.services.audit_service import AuditService
from app.modules.rbac.services.rbac_service import RbacService

DEFAULT_NAME = "Default"
STEP_FIELDS = tuple(StepInput.model_fields)


def _snapshot(workflow: ApprovalWorkflow) -> dict:
    return {
        "name": workflow.name,
        "active": workflow.active,
        "priority": workflow.priority,
        "conditions": workflow.conditions,
        "steps": [
            {
                name: value
                for name in STEP_FIELDS
                if (value := getattr(step, name)) is not None
            }
            for step in workflow.steps
        ],
    }


class WorkflowService:
    """Who approves what. Used while a company is set up, so it needs little."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.settings = SettingsRepository(session)
        self.workflows = WorkflowRepository(session)
        self.rbac = RbacService(session)
        self.audit = AuditService(session)

    async def ensure_defaults(self, module: str) -> None:
        """One default workflow for each type of subject. Edits are kept."""
        async with transaction(self.session):
            await self.settings.lock()
            types = registry.subject_types({module})
            existing = {
                workflow.subject_type
                for workflow in await self.workflows.for_types(t.code for t in types)
                if workflow.is_default
            }
            roles = {role.code: role.id for role in await self.rbac.list_roles()}
            for kind in types:
                if kind.code in existing:
                    continue
                workflow = await self.workflows.add(
                    ApprovalWorkflow(
                        subject_type=kind.code,
                        name=DEFAULT_NAME,
                        conditions={},
                        is_default=True,
                        steps=[],
                    )
                )
                for position, step in enumerate(kind.default_steps, 1):
                    self._add_step(
                        workflow,
                        position,
                        {
                            "approver_kind": step.kind,
                            "line_level": step.level,
                            "approver_ref": roles.get(step.role),
                            "mode": StepMode.ANY_ONE,
                        },
                    )
                await self.session.flush()

    async def list_all(self, modules: set[str]) -> list[ApprovalWorkflow]:
        return await self.workflows.for_types(
            kind.code for kind in registry.subject_types(modules)
        )

    async def create(self, data: WorkflowCreate) -> ApprovalWorkflow:
        async with transaction(self.session):
            await self.settings.lock()
            await self._check_name(data.subject_type, data.name, None)
            workflow = await self.workflows.add(
                ApprovalWorkflow(
                    subject_type=data.subject_type,
                    name=data.name,
                    active=data.active,
                    priority=data.priority,
                    conditions=data.conditions.stored(),
                    steps=[],
                )
            )
            self._set_steps(workflow, data.steps)
            await self.session.flush()
            await self.audit.record(
                "approvals.workflow.create",
                "approval_workflow",
                workflow.id,
                after={"subject_type": workflow.subject_type} | _snapshot(workflow),
            )
        return workflow

    async def update(self, workflow_id: UUID, data: WorkflowUpdate) -> ApprovalWorkflow:
        """Requests that wait already keep the steps they started with."""
        async with transaction(self.session):
            await self.settings.lock()
            workflow = await self.workflows.get(workflow_id)
            if workflow is None:
                raise NotFoundError
            conditions = data.conditions.stored()
            if workflow.is_default and (conditions or not data.active):
                raise DefaultWorkflowError
            await self._check_name(workflow.subject_type, data.name, workflow)
            before = _snapshot(workflow)
            workflow.name = data.name
            workflow.active = data.active
            workflow.priority = data.priority
            workflow.conditions = conditions
            self._set_steps(workflow, data.steps)
            await self.session.flush()
            if (after := _snapshot(workflow)) != before:
                await self.audit.record(
                    "approvals.workflow.update",
                    "approval_workflow",
                    workflow.id,
                    before=before,
                    after=after,
                )
        return workflow

    async def read_settings(self) -> ApprovalSettings:
        async with transaction(self.session):
            return await self.settings.read()

    async def update_settings(self, data: SettingsInput) -> ApprovalSettings:
        async with transaction(self.session):
            settings = await self.settings.lock()
            values = data.model_dump()
            before = {name: getattr(settings, name) for name in values}
            for name, value in values.items():
                setattr(settings, name, value)
            await self.session.flush()
            if before != values:
                await self.audit.record(
                    "approvals.settings.update",
                    "approval_settings",
                    settings.id,
                    before=before,
                    after=values,
                )
        return settings

    async def _check_name(
        self, subject_type: str, name: str, own: ApprovalWorkflow | None
    ) -> None:
        same = await self.workflows.find_named(subject_type, name)
        if same and same is not own:
            raise FieldsError({"name": "Already used"})

    def _set_steps(self, workflow: ApprovalWorkflow, steps: list[StepInput]) -> None:
        """Rows are reused by position: a new row may not take one that still exists."""
        del workflow.steps[len(steps) :]
        for position, data in enumerate(steps, 1):
            values = data.model_dump()
            if position <= len(workflow.steps):
                for name, value in values.items():
                    setattr(workflow.steps[position - 1], name, value)
            else:
                self._add_step(workflow, position, values)

    @staticmethod
    def _add_step(workflow: ApprovalWorkflow, position: int, values: dict) -> None:
        workflow.steps.append(
            WorkflowStep(tenant_id=workflow.tenant_id, position=position, **values)
        )
