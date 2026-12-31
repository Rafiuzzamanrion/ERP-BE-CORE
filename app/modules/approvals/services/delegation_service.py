from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import transaction
from app.core.exceptions import FieldsError, ForbiddenError, NotFoundError
from app.core.permissions import Scope
from app.core.timezone import today
from app.modules.approvals import registry
from app.modules.approvals.exceptions import DelegationOverlapError
from app.modules.approvals.models.approval_model import ApprovalDelegation
from app.modules.approvals.repositories.approval_repository import (
    DelegationRepository,
    SettingsRepository,
)
from app.modules.approvals.schemas.approval_schema import (
    DelegationInput,
    DelegationPublic,
    PeopleQuery,
    PersonName,
)
from app.modules.approvals.services import approval_rules as rules
from app.modules.approvals.services.people_service import PeopleService
from app.modules.audit.services.audit_service import AuditService


def _values(row: ApprovalDelegation) -> dict:
    return {
        "user_id": row.user_id,
        "delegate_user_id": row.delegate_user_id,
        "starts_on": row.starts_on,
        "ends_on": row.ends_on,
    }


class DelegationService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.delegations = DelegationRepository(session)
        self.settings = SettingsRepository(session)
        self.people = PeopleService(session)
        self.audit = AuditService(session)

    async def list_current(self, user_id: UUID, scope: Scope) -> list[DelegationPublic]:
        """Those that are not over. Administrators see everybody's."""
        rows = await self.delegations.not_over(
            today(), None if scope is Scope.ALL else user_id
        )
        return await self._present(rows)

    async def create(
        self, data: DelegationInput, caller: UUID, scope: Scope
    ) -> DelegationPublic:
        user_id = data.user_id or caller
        if user_id != caller and scope is not Scope.ALL:
            raise ForbiddenError
        errors = {}
        if data.ends_on < data.starts_on:
            errors["ends_on"] = "Choose a day from the first day on"
        elif data.ends_on < today():
            errors["ends_on"] = "Choose a day from today on"
        if data.delegate_user_id == user_id:
            errors["delegate_user_id"] = "Choose somebody else"
        if any(registry.subject_type(code) is None for code in data.subject_types):
            errors["subject_types"] = "Choose another one"
        active = await self.people.members.active_among(
            {user_id, data.delegate_user_id}
        )
        for field, value in (
            ("user_id", user_id),
            ("delegate_user_id", data.delegate_user_id),
        ):
            if value not in active:
                errors[field] = "Choose somebody who works here"
        if errors:
            raise FieldsError(errors)
        async with transaction(self.session):
            await self.settings.lock()
            row = ApprovalDelegation(**data.model_dump() | {"user_id": user_id})
            for other in await self.delegations.not_over(today(), user_id):
                if other.user_id == user_id and rules.overlaps(row, other):
                    raise DelegationOverlapError
            await self.delegations.add(row)
            await self.audit.record(
                "approvals.delegation.create",
                "approval_delegation",
                row.id,
                after=_values(row),
            )
        return (await self._present([row]))[0]

    async def delete(self, delegation_id: UUID, caller: UUID, scope: Scope) -> None:
        """What the delegate has got already stays with them."""
        async with transaction(self.session):
            row = await self.delegations.get(delegation_id, for_update=True)
            if row is None or (scope is not Scope.ALL and row.user_id != caller):
                raise NotFoundError
            await self.audit.record(
                "approvals.delegation.delete",
                "approval_delegation",
                row.id,
                before=_values(row),
            )
            await self.delegations.delete(row)

    async def search_people(self, query: PeopleQuery) -> tuple[list[PersonName], int]:
        """Names only: everybody may choose a colleague to approve for them."""
        members = await self.people.members.all_active()
        users, total = await self.people.users.search_among(
            members, query.search, query
        )
        return [PersonName(id=user.id, name=user.name) for user in users], total

    async def _present(self, rows: list[ApprovalDelegation]) -> list[DelegationPublic]:
        names = await self.people.names(
            {row.user_id for row in rows} | {row.delegate_user_id for row in rows}
        )
        return [
            DelegationPublic(
                id=row.id,
                user=names[row.user_id],
                delegate=names[row.delegate_user_id],
                starts_on=row.starts_on,
                ends_on=row.ends_on,
                subject_types=row.subject_types,
                reason=row.reason,
                is_active=row.starts_on <= today() <= row.ends_on,
            )
            for row in rows
        ]
