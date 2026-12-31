from collections.abc import Iterable, Sequence
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today
from app.modules.approvals.constants import (
    FALLBACK_ROLES,
    ApproverKind,
    EscalateTo,
)
from app.modules.approvals.models.approval_model import WorkflowStep
from app.modules.approvals.registry import Person
from app.modules.approvals.repositories.approval_repository import DelegationRepository
from app.modules.approvals.schemas.approval_schema import PersonName
from app.modules.approvals.services import approval_rules as rules
from app.modules.approvals.services.approval_rules import Assignment
from app.modules.rbac.services.rbac_service import RbacService
from app.modules.users.services.membership_service import MembershipService
from app.modules.users.services.user_service import UserService


class PeopleService:
    """Turns the steps of a workflow into accounts of people who work here."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.members = MembershipService(session)
        self.users = UserService(session)
        self.rbac = RbacService(session)
        self.delegations = DelegationRepository(session)

    async def snapshot(self, step: WorkflowStep, person: Person | None) -> dict:
        """The step as a request keeps it, with whom it means today."""
        found = await self._find(step, person)
        return {
            "position": step.position,
            "approver_kind": step.approver_kind.value,
            "line_level": step.line_level,
            "approver_ref": step.approver_ref and str(step.approver_ref),
            "mode": step.mode.value,
            "escalate_after_hours": step.escalate_after_hours,
            "escalate_to": step.escalate_to and step.escalate_to.value,
            "escalate_to_ref": step.escalate_to_ref and str(step.escalate_to_ref),
            "approver_ids": [str(user_id) for user_id in found],
        }

    async def assign(
        self,
        step: dict,
        subject_type: str,
        excluded: set[UUID],
        *,
        escalated: bool = False,
    ) -> list[Assignment]:
        """Who gets a task. `escalated` skips the people of the step itself."""
        groups = await self._later_groups(step)
        if not escalated:
            wanted = {UUID(user_id) for user_id in step["approver_ids"]}
            groups.insert(0, sorted(await self.members.active_among(wanted)))
        return rules.assign(
            groups, excluded=excluded, delegates=await self._delegates(subject_type)
        )

    async def names(self, user_ids: Iterable[UUID | None]) -> dict[UUID, PersonName]:
        users = await self.users.get_many(set(user_ids) - {None})
        return {key: PersonName(id=key, name=user.name) for key, user in users.items()}

    async def role_names(self) -> dict[UUID, str]:
        return {role.id: role.name for role in await self.rbac.list_roles()}

    async def _find(self, step: WorkflowStep, person: Person | None) -> Sequence[UUID]:
        match step.approver_kind:
            case ApproverKind.ROLE:
                return await self._in_role(step.approver_ref)
            case ApproverKind.USER:
                return [step.approver_ref]
            case ApproverKind.DEPARTMENT_HEAD:
                found = person and person.department_head
            case ApproverKind.LINE_MANAGER:
                level = step.line_level or 1
                managers = person.managers if person else ()
                found = managers[level - 1] if len(managers) >= level else None
        return [found] if found else []

    async def _later_groups(self, step: dict) -> list[Sequence[UUID]]:
        groups: list[Sequence[UUID]] = []
        if step["escalate_to"]:
            ref = UUID(step["escalate_to_ref"])
            groups.append(
                await self._in_role(ref)
                if step["escalate_to"] == EscalateTo.ROLE
                else sorted(await self.members.active_among({ref}))
            )
        codes = {role.code: role.id for role in await self.rbac.list_roles()}
        for code in FALLBACK_ROLES:
            if code in codes:
                groups.append(await self._in_role(codes[code]))
        return groups

    async def _in_role(self, role_id: UUID) -> list[UUID]:
        return sorted(await self.members.active_users_in_role(role_id))

    async def _delegates(self, subject_type: str) -> dict[UUID, UUID]:
        day = today()
        found = rules.delegates_on(
            await self.delegations.not_over(day), day, subject_type
        )
        active = await self.members.active_among(set(found.values()))
        return {key: value for key, value in found.items() if value in active}
