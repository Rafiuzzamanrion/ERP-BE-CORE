from dataclasses import asdict
from datetime import datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import get_context
from app.core.database import on_commit, transaction
from app.core.events import publish_event
from app.core.exceptions import FieldsError
from app.core.permissions import Scope
from app.core.queue import enqueue_job
from app.core.tenancy import current_tenant_id
from app.core.timezone import utcnow
from app.modules.approvals import registry
from app.modules.approvals.constants import (
    REQUEST_READ,
    RequestStatus,
    StepMode,
    TaskStatus,
)
from app.modules.approvals.events import (
    REQUEST_APPROVED,
    REQUEST_REJECTED,
    REQUEST_SUBMITTED,
    REQUEST_WITHDRAWN,
)
from app.modules.approvals.exceptions import (
    ApprovalClosedError,
    ApprovalNotFoundError,
    ApprovalPendingError,
    NoApproverError,
    NoWorkflowError,
)
from app.modules.approvals.models.approval_model import ApprovalRequest, ApprovalTask
from app.modules.approvals.registry import Context
from app.modules.approvals.repositories.approval_repository import (
    RequestRepository,
    SettingsRepository,
    TaskRepository,
    WorkflowRepository,
)
from app.modules.approvals.schemas.approval_schema import (
    DecideInput,
    Decision,
    FactPublic,
    PersonName,
    Preview,
    PreviewInput,
    PreviewStep,
    RequestDetail,
    RequestItem,
    RequestQuery,
    RequestStep,
    TaskItem,
    TaskQuery,
)
from app.modules.approvals.services import approval_rules as rules
from app.modules.approvals.services.approval_rules import Assignment
from app.modules.approvals.services.people_service import PeopleService
from app.modules.audit.services.audit_service import AuditService
from app.modules.notifications.services.notification_service import NotificationService
from app.modules.rbac.schemas.role_schema import Access

EMAIL_JOB = "send_notification_email"


class ApprovalService:
    """The approval engine. Other modules use `submit`, `cancel` and the events."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.requests = RequestRepository(session)
        self.tasks = TaskRepository(session)
        self.workflows = WorkflowRepository(session)
        self.settings = SettingsRepository(session)
        self.people = PeopleService(session)
        self.notifications = NotificationService(session)
        self.audit = AuditService(session)

    # --- For other modules ---------------------------------------------------------

    async def submit(
        self, subject_type: str, subject_id: UUID, context: Context, summary: str
    ) -> ApprovalRequest:
        """Ask for approval in the name of the caller. Never approves by itself."""
        requested_by = get_context().actor_id
        async with transaction(self.session):
            if await self.requests.pending_for(subject_type, subject_id):
                raise ApprovalPendingError
            workflow = await self._pick(subject_type, context)
            person = await registry.find_person(self.session, context.employee_id)
            request = ApprovalRequest(
                subject_type=subject_type,
                subject_id=subject_id,
                requested_by=requested_by,
                summary=summary[:255],
                context={
                    key: value if isinstance(value, int) else str(value)
                    for key, value in asdict(context).items()
                    if value is not None
                },
                about_user_id=person.user_id if person else None,
                workflow_id=workflow.id,
                steps=[
                    await self.people.snapshot(step, person) for step in workflow.steps
                ],
                status=RequestStatus.PENDING,
                current_position=1,
            )
            for step in request.steps:
                # Better to hear now than after the first approval.
                await self._assign(request, step)
            await self.requests.add(request)
            await self.audit.record(
                "approvals.request.submit",
                "approval_request",
                request.id,
                after={"subject_type": subject_type, "workflow": workflow.name},
            )
            self._publish(REQUEST_SUBMITTED, request)
            await self._open_step(request)
        return request

    async def cancel(self, subject_type: str, subject_id: UUID) -> None:
        """The module that asked has closed its record. It gets no event for this."""
        async with transaction(self.session):
            request = await self.requests.pending_for(subject_type, subject_id)
            if request:
                request = await self._lock(request.id)
                await self._close(request, RequestStatus.CANCELLED)

    # --- For the people involved ---------------------------------------------------

    async def withdraw(self, request_id: UUID, user_id: UUID) -> None:
        async with transaction(self.session):
            request = await self._lock(request_id)
            if request.requested_by != user_id:
                raise ApprovalNotFoundError
            await self._close(request, RequestStatus.WITHDRAWN)
            self._publish(REQUEST_WITHDRAWN, request)

    async def decide(self, task_id: UUID, user_id: UUID, data: DecideInput) -> None:
        async with transaction(self.session):
            task = await self.tasks.get(task_id)
            if task is None or task.approver_user_id != user_id:
                raise ApprovalNotFoundError
            request = await self._lock(task.request_id)
            tasks = await self.tasks.of_request(request.id)
            if task.status is not TaskStatus.OPEN:
                raise ApprovalClosedError
            if not data.approve and not data.comment:
                raise FieldsError({"comment": "Say why"})
            task.status = TaskStatus.APPROVED if data.approve else TaskStatus.REJECTED
            task.comment = data.comment
            task.decided_at = utcnow()
            await self.audit.record(
                f"approvals.request.{'approve' if data.approve else 'reject'}",
                "approval_request",
                request.id,
                after={
                    "step": task.position,
                    "comment": data.comment or None,
                    "on_behalf_of": task.on_behalf_of_user_id,
                },
            )
            if not data.approve:
                await self._finish(request, RequestStatus.REJECTED)
                return
            step = request.steps[task.position - 1]
            now = [t for t in tasks if t.position == task.position]
            if not rules.is_step_done(StepMode(step["mode"]), [t.status for t in now]):
                return
            self._skip(now)
            if task.position == len(request.steps):
                await self._finish(request, RequestStatus.APPROVED)
            else:
                request.current_position = task.position + 1
                await self._open_step(request)

    async def count_waiting(self, user_id: UUID) -> int:
        return await self.tasks.count_open(user_id)

    async def list_waiting(
        self, user_id: UUID, query: TaskQuery
    ) -> tuple[list[TaskItem], int]:
        tasks, total = await self.tasks.open_page(user_id, query)
        requests = await self.requests.many(task.request_id for task in tasks)
        names = await self.people.names(
            {r.requested_by for r in requests.values()}
            | {task.on_behalf_of_user_id for task in tasks}
        )
        return [
            TaskItem(
                id=task.id,
                request=self._item(requests[task.request_id], names),
                on_behalf_of=names.get(task.on_behalf_of_user_id),
                is_escalated=task.escalated_at is not None,
                created_at=task.created_at,
            )
            for task in tasks
        ], total

    async def list_requests(
        self, user_id: UUID, query: RequestQuery, access: Access
    ) -> tuple[list[RequestItem], int]:
        sees_all = access.permissions[REQUEST_READ] is Scope.ALL
        rows, total = await self.requests.list_page(
            query, None if query.view == "all" and sees_all else user_id
        )
        names = await self.people.names(row.requested_by for row in rows)
        return [self._item(row, names) for row in rows], total

    async def detail(
        self, request_id: UUID, user_id: UUID, access: Access
    ) -> RequestDetail:
        request = await self.requests.get(request_id)
        if request is None:
            raise ApprovalNotFoundError
        kind = registry.subject_type(request.subject_type)
        tasks = await self.tasks.of_request(request.id)
        takes_part = request.requested_by == user_id or any(
            user_id in (t.approver_user_id, t.on_behalf_of_user_id) for t in tasks
        )
        reads_all = Scope.ALL in (
            access.permissions.get(REQUEST_READ),
            access.permissions.get(kind.reader_permission) if kind else None,
        )
        if not (takes_part or reads_all or request.about_user_id == user_id):
            raise ApprovalNotFoundError
        names = await self.people.names(
            {request.requested_by}
            | {t.approver_user_id for t in tasks}
            | {t.on_behalf_of_user_id for t in tasks}
        )
        mine = next(
            (
                t.id
                for t in tasks
                if t.approver_user_id == user_id and t.status is TaskStatus.OPEN
            ),
            None,
        )
        is_pending = request.status is RequestStatus.PENDING
        facts = await kind.facts(self.session, request.subject_id) if kind else []
        employee_id = request.context.get("employee_id")
        return RequestDetail(
            **self._item(request, names).model_dump(),
            employee_id=employee_id,
            facts=[FactPublic.model_validate(fact) for fact in facts],
            # Somebody reads what was decided about them, not what was said.
            steps=await self._steps(
                request, tasks, names, with_comments=takes_part or reads_all
            ),
            my_task_id=mine if is_pending else None,
            can_withdraw=is_pending and request.requested_by == user_id,
        )

    async def preview(self, data: PreviewInput) -> Preview:
        """Which workflow and which people a new request would get today."""
        person = await registry.find_person(self.session, data.employee_id)
        if person is None:
            raise FieldsError({"employee_id": "Choose another one"})
        context = Context(**asdict(person.context) | {"amount": data.amount})
        workflow = await self._pick(data.subject_type, context)
        found = {}
        for step in workflow.steps:
            snapshot = await self.people.snapshot(step, person)
            try:
                assignments = await self.people.assign(
                    snapshot, data.subject_type, {person.user_id}
                )
            except rules.NoApprover:
                raise NoApproverError from None
            found[step.position] = [a.approver_id for a in assignments]
        names = await self.people.names({u for ids in found.values() for u in ids})
        return Preview(
            workflow_id=workflow.id,
            workflow_name=workflow.name,
            steps=[
                PreviewStep(
                    position=step.position,
                    mode=step.mode,
                    people=[names[user_id] for user_id in found[step.position]],
                )
                for step in workflow.steps
            ],
        )

    # --- Reminders and escalation --------------------------------------------------

    async def chase(self) -> tuple[int, int]:
        """Remind of what waits too long, or give it to somebody else. Each once.

        For the current tenant. Returns how many reminders and escalations there were.
        """
        reminded = escalated = 0
        async with transaction(self.session):
            settings = await self.settings.read()
            now = utcnow()
            for request_id in await self.tasks.requests_with_open():
                request = await self._lock(request_id, must_be_pending=False)
                tasks = await self.tasks.of_request(request_id)
                step = request.steps[request.current_position - 1]
                hours = step["escalate_after_hours"] or settings.escalation_hours
                late = [
                    task
                    for task in tasks
                    if task.status is TaskStatus.OPEN
                    and task.escalated_at is None
                    and rules.is_older_than(task.created_at, hours, now)
                ]
                if late:
                    escalated += await self._escalate(request, step, tasks, late)
                for task in tasks:
                    if (
                        task.status is TaskStatus.OPEN
                        and task.reminded_at is None
                        and rules.is_older_than(
                            task.created_at, settings.reminder_hours, now
                        )
                    ):
                        task.reminded_at = now
                        reminded += 1
                        await self._notify(
                            task.approver_user_id,
                            "approvals.task.reminder",
                            f"Still waiting for you: {request.summary}",
                            request,
                        )
        return reminded, escalated

    async def _escalate(
        self,
        request: ApprovalRequest,
        step: dict,
        tasks: list[ApprovalTask],
        late: list[ApprovalTask],
    ) -> int:
        now = utcnow()
        for task in late:
            task.escalated_at = now
        had_it = {
            task.approver_user_id
            for task in tasks
            if task.position == request.current_position
        }
        try:
            assignments = await self.people.assign(
                step,
                request.subject_type,
                self._excluded(request) | had_it,
                escalated=True,
            )
        except rules.NoApprover:
            # Nobody else is left, so it stays where it is.
            return 0
        for task in late:
            task.status = TaskStatus.EXPIRED
        await self._add_tasks(
            request,
            assignments,
            "approvals.task.escalated",
            "Escalated to you",
            escalated_at=now,
        )
        await self.audit.record(
            "approvals.request.escalate",
            "approval_request",
            request.id,
            after={"step": request.current_position, "tasks": len(late)},
        )
        return len(late)

    # --- Helpers -------------------------------------------------------------------

    async def _pick(self, subject_type: str, context: Context):
        try:
            return rules.pick(await self.workflows.for_types([subject_type]), context)
        except rules.NoWorkflow:
            raise NoWorkflowError from None

    async def _lock(
        self, request_id: UUID, *, must_be_pending: bool = True
    ) -> ApprovalRequest:
        """Two people may decide at the same moment."""
        request = await self.requests.get(request_id, for_update=True)
        if request is None:
            raise ApprovalNotFoundError
        if must_be_pending and request.status is not RequestStatus.PENDING:
            raise ApprovalClosedError
        return request

    @staticmethod
    def _excluded(request: ApprovalRequest) -> set[UUID]:
        """Who asked, and whom it is about."""
        return {request.requested_by, request.about_user_id} - {None}

    async def _assign(self, request: ApprovalRequest, step: dict) -> list[Assignment]:
        try:
            return await self.people.assign(
                step, request.subject_type, self._excluded(request)
            )
        except rules.NoApprover:
            raise NoApproverError from None

    async def _open_step(self, request: ApprovalRequest) -> None:
        step = request.steps[request.current_position - 1]
        await self._add_tasks(
            request,
            await self._assign(request, step),
            "approvals.task.assigned",
            "Waiting for your approval",
        )

    async def _add_tasks(
        self,
        request: ApprovalRequest,
        assignments: list[Assignment],
        type: str,
        title: str,
        *,
        escalated_at: datetime | None = None,
    ) -> None:
        for assignment in assignments:
            await self.tasks.add(
                ApprovalTask(
                    request_id=request.id,
                    position=request.current_position,
                    approver_user_id=assignment.approver_id,
                    on_behalf_of_user_id=assignment.on_behalf_of,
                    status=TaskStatus.OPEN,
                    escalated_at=escalated_at,
                )
            )
            await self._notify(
                assignment.approver_id, type, f"{title}: {request.summary}", request
            )

    @staticmethod
    def _skip(tasks: list[ApprovalTask]) -> None:
        for task in tasks:
            if task.status is TaskStatus.OPEN:
                task.status = TaskStatus.SKIPPED

    async def _close(self, request: ApprovalRequest, status: RequestStatus) -> None:
        self._skip(await self.tasks.of_request(request.id))
        request.status = status
        request.decided_at = utcnow()
        await self.audit.record(
            f"approvals.request.{status.value}",
            "approval_request",
            request.id,
            after={"subject_type": request.subject_type},
        )

    async def _finish(self, request: ApprovalRequest, status: RequestStatus) -> None:
        self._skip(await self.tasks.of_request(request.id))
        request.status = status
        request.decided_at = utcnow()
        is_approved = status is RequestStatus.APPROVED
        self._publish(REQUEST_APPROVED if is_approved else REQUEST_REJECTED, request)
        await self._notify(
            request.requested_by,
            f"approvals.request.{status.value}",
            f"{'Approved' if is_approved else 'Rejected'}: {request.summary}",
            request,
        )

    async def _notify(
        self, user_id: UUID, type: str, title: str, request: ApprovalRequest
    ) -> None:
        notification = await self.notifications.notify(
            user_id,
            type=type,
            title=title[:255],
            data={"request_id": str(request.id)},
        )
        if (await self.settings.read()).email_notifications:
            tenant_id = current_tenant_id(self.session)
            on_commit(
                self.session,
                lambda: enqueue_job(EMAIL_JOB, str(tenant_id), str(notification.id)),
            )

    def _publish(self, event: str, request: ApprovalRequest) -> None:
        publish_event(
            self.session,
            event,
            {
                "request_id": str(request.id),
                "subject_type": request.subject_type,
                "subject_id": str(request.subject_id),
            },
            current_tenant_id(self.session),
        )

    @staticmethod
    def _item(request: ApprovalRequest, names: dict[UUID, PersonName]) -> RequestItem:
        kind = registry.subject_type(request.subject_type)
        return RequestItem(
            id=request.id,
            subject_type=request.subject_type,
            subject_name=kind.name if kind else request.subject_type,
            subject_id=request.subject_id,
            summary=request.summary,
            status=request.status,
            requested_by=names[request.requested_by],
            current_position=request.current_position,
            step_count=len(request.steps),
            created_at=request.created_at,
            decided_at=request.decided_at,
        )

    async def _steps(
        self,
        request: ApprovalRequest,
        tasks: list[ApprovalTask],
        names: dict[UUID, PersonName],
        *,
        with_comments: bool,
    ) -> list[RequestStep]:
        roles = await self.people.role_names()
        steps = []
        for step in request.steps:
            position = step["position"]
            if position < request.current_position:
                state = "done"
            elif position > request.current_position:
                state = "upcoming"
            else:
                state = {
                    RequestStatus.PENDING: "current",
                    RequestStatus.APPROVED: "done",
                    RequestStatus.REJECTED: "rejected",
                }.get(request.status, "stopped")
            ref = step["approver_ref"]
            steps.append(
                RequestStep(
                    position=position,
                    approver_kind=step["approver_kind"],
                    line_level=step["line_level"],
                    role_name=roles.get(UUID(ref)) if ref else None,
                    mode=step["mode"],
                    state=state,
                    decisions=[
                        Decision(
                            person=names[task.approver_user_id],
                            on_behalf_of=names.get(task.on_behalf_of_user_id),
                            status=task.status,
                            comment=task.comment if with_comments else "",
                            decided_at=task.decided_at,
                        )
                        for task in tasks
                        if task.position == position
                    ],
                )
            )
        return steps
