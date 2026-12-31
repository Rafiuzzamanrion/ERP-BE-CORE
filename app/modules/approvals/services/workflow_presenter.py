from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import FieldsError
from app.modules.approvals import registry
from app.modules.approvals.constants import ApproverKind, EscalateTo
from app.modules.approvals.models.approval_model import ApprovalWorkflow
from app.modules.approvals.schemas.approval_schema import (
    StepInput,
    StepPublic,
    WorkflowCreate,
    WorkflowPublic,
    WorkflowUpdate,
)
from app.modules.approvals.services.people_service import PeopleService
from app.modules.approvals.services.workflow_service import (
    STEP_FIELDS,
    WorkflowService,
)
from app.modules.tenants.services.tenant_service import TenantService


class WorkflowPresenter:
    """`WorkflowService` for the settings page: with names, and checks of people.

    Apart from it, because companies are set up with that one, and this one needs the
    services of companies and their members.
    """

    def __init__(self, session: AsyncSession):
        self.workflows = WorkflowService(session)
        self.people = PeopleService(session)
        self.tenants = TenantService(session)

    async def subject_types(self, tenant_id: UUID) -> list[registry.SubjectType]:
        return registry.subject_types(await self.tenants.active_modules(tenant_id))

    async def list_all(self, tenant_id: UUID) -> list[WorkflowPublic]:
        modules = await self.tenants.active_modules(tenant_id)
        return await self._present(await self.workflows.list_all(modules))

    async def create(self, data: WorkflowCreate, tenant_id: UUID) -> WorkflowPublic:
        if data.subject_type not in {
            kind.code for kind in await self.subject_types(tenant_id)
        }:
            raise FieldsError({"subject_type": "Choose another one"})
        await self._check_steps(data.steps)
        return (await self._present([await self.workflows.create(data)]))[0]

    async def update(self, workflow_id: UUID, data: WorkflowUpdate) -> WorkflowPublic:
        await self._check_steps(data.steps)
        workflow = await self.workflows.update(workflow_id, data)
        return (await self._present([workflow]))[0]

    async def _check_steps(self, steps: list[StepInput]) -> None:
        roles = await self.people.role_names()
        errors = {}
        for number, step in enumerate(steps):
            for field, is_role, ref in (
                (
                    "approver_ref",
                    step.approver_kind is ApproverKind.ROLE,
                    step.approver_ref,
                ),
                (
                    "escalate_to_ref",
                    step.escalate_to is EscalateTo.ROLE,
                    step.escalate_to_ref,
                ),
            ):
                if ref is None:
                    continue
                known = (
                    ref in roles
                    if is_role
                    else await self.people.members.active_among({ref})
                )
                if not known:
                    errors[f"steps.{number}.{field}"] = "Choose another one"
        if errors:
            raise FieldsError(errors)

    async def _present(self, rows: list[ApprovalWorkflow]) -> list[WorkflowPublic]:
        names: dict[UUID, str] = await self.people.role_names()
        refs = {
            ref
            for row in rows
            for step in row.steps
            for ref in (step.approver_ref, step.escalate_to_ref)
        }
        names |= {k: p.name for k, p in (await self.people.names(refs)).items()}
        return [
            WorkflowPublic(
                **{
                    name: getattr(row, name)
                    for name in WorkflowPublic.model_fields
                    if name != "steps"
                },
                steps=[
                    StepPublic(
                        position=step.position,
                        **{name: getattr(step, name) for name in STEP_FIELDS},
                        approver_name=names.get(step.approver_ref),
                        escalate_to_name=names.get(step.escalate_to_ref),
                    )
                    for step in row.steps
                ],
            )
            for row in rows
        ]
