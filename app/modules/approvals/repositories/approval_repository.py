from collections.abc import Iterable
from datetime import date
from uuid import UUID

from sqlalchemy import exists, func, or_, select
from sqlalchemy.dialects.postgresql import insert

from app.core.base_repository import BaseRepository
from app.core.tenancy import current_tenant_id
from app.modules.approvals.constants import RequestStatus, TaskStatus
from app.modules.approvals.models.approval_model import (
    ApprovalDelegation,
    ApprovalRequest,
    ApprovalSettings,
    ApprovalTask,
    ApprovalWorkflow,
)
from app.modules.approvals.schemas.approval_schema import RequestQuery, TaskQuery


class SettingsRepository(BaseRepository[ApprovalSettings]):
    model = ApprovalSettings

    async def read(self) -> ApprovalSettings:
        return await self.session.scalar(self.query()) or await self.lock()

    async def lock(self) -> ApprovalSettings:
        """Locked until the transaction ends."""
        await self.session.execute(
            insert(ApprovalSettings)
            .values(tenant_id=current_tenant_id(self.session))
            .on_conflict_do_nothing(index_elements=["tenant_id"])
        )
        statement = self.query().with_for_update()
        return (
            await self.session.scalars(
                statement.execution_options(populate_existing=True)
            )
        ).one()


class WorkflowRepository(BaseRepository[ApprovalWorkflow]):
    model = ApprovalWorkflow

    async def for_types(self, codes: Iterable[str]) -> list[ApprovalWorkflow]:
        """In the order in which they are tried: the default comes last."""
        return await self.all(
            self.query()
            .where(ApprovalWorkflow.subject_type.in_(list(codes)))
            .order_by(
                ApprovalWorkflow.subject_type,
                ApprovalWorkflow.is_default,
                ApprovalWorkflow.priority.desc(),
                ApprovalWorkflow.id,
            )
        )

    async def find_named(self, subject_type: str, name: str) -> ApprovalWorkflow | None:
        return await self.session.scalar(
            self.query()
            .where(
                ApprovalWorkflow.subject_type == subject_type,
                func.lower(ApprovalWorkflow.name) == name.lower(),
            )
            .limit(1)
        )


class RequestRepository(BaseRepository[ApprovalRequest]):
    model = ApprovalRequest

    async def pending_for(
        self, subject_type: str, subject_id: UUID
    ) -> ApprovalRequest | None:
        return await self.session.scalar(
            self.query().where(
                ApprovalRequest.subject_type == subject_type,
                ApprovalRequest.subject_id == subject_id,
                ApprovalRequest.status == RequestStatus.PENDING,
            )
        )

    async def list_page(
        self, query: RequestQuery, only_requested_by: UUID | None
    ) -> tuple[list[ApprovalRequest], int]:
        statement = self.query()
        if only_requested_by:
            statement = statement.where(
                ApprovalRequest.requested_by == only_requested_by
            )
        if query.status:
            statement = statement.where(ApprovalRequest.status == query.status)
        if query.search:
            statement = statement.where(
                ApprovalRequest.summary.icontains(query.search, autoescape=True)
            )
        return await self.page(statement.order_by(ApprovalRequest.id.desc()), query)

    async def many(self, ids: Iterable[UUID]) -> dict[UUID, ApprovalRequest]:
        rows = await self.all(self.query().where(ApprovalRequest.id.in_(list(ids))))
        return {row.id: row for row in rows}


class TaskRepository(BaseRepository[ApprovalTask]):
    model = ApprovalTask

    async def of_request(self, request_id: UUID) -> list[ApprovalTask]:
        """Read again, because a lock on the request may have been waited for."""
        return await self.all(
            self.query()
            .where(ApprovalTask.request_id == request_id)
            .order_by(ApprovalTask.position, ApprovalTask.id)
            .execution_options(populate_existing=True)
        )

    async def open_page(
        self, user_id: UUID, query: TaskQuery
    ) -> tuple[list[ApprovalTask], int]:
        statement = self.query().where(
            ApprovalTask.approver_user_id == user_id,
            ApprovalTask.status == TaskStatus.OPEN,
        )
        if query.search:
            statement = statement.where(
                exists().where(
                    ApprovalRequest.id == ApprovalTask.request_id,
                    ApprovalRequest.summary.icontains(query.search, autoescape=True),
                )
            )
        return await self.page(statement.order_by(ApprovalTask.id), query)

    async def count_open(self, user_id: UUID) -> int:
        statement = (
            select(func.count())
            .select_from(ApprovalTask)
            .where(
                ApprovalTask.tenant_id == current_tenant_id(self.session),
                ApprovalTask.approver_user_id == user_id,
                ApprovalTask.status == TaskStatus.OPEN,
            )
        )
        return await self.session.scalar(statement) or 0

    async def requests_with_open(self) -> list[UUID]:
        rows = await self.session.scalars(
            select(ApprovalTask.request_id)
            .where(
                ApprovalTask.tenant_id == current_tenant_id(self.session),
                ApprovalTask.status == TaskStatus.OPEN,
            )
            .distinct()
        )
        return list(rows)


class DelegationRepository(BaseRepository[ApprovalDelegation]):
    model = ApprovalDelegation

    async def not_over(
        self, today: date, person: UUID | None = None
    ) -> list[ApprovalDelegation]:
        """`person`: only what they gave or got."""
        statement = self.query().where(ApprovalDelegation.ends_on >= today)
        if person:
            statement = statement.where(
                or_(
                    ApprovalDelegation.user_id == person,
                    ApprovalDelegation.delegate_user_id == person,
                )
            )
        return await self.all(
            statement.order_by(ApprovalDelegation.starts_on, ApprovalDelegation.id)
        )
