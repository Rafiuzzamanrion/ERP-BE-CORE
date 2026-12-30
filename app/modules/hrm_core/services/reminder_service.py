from dataclasses import dataclass
from datetime import date, timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import transaction
from app.core.logger import create_logger
from app.modules.hrm_core.constants import DOCUMENT_MANAGE
from app.modules.hrm_core.models.document_model import (
    DocumentReminder,
    EmployeeDocument,
)
from app.modules.hrm_core.models.employee_model import Employee
from app.modules.hrm_core.repositories.document_repository import (
    DocumentRepository,
    DocumentTypeRepository,
    ReminderRepository,
)
from app.modules.hrm_core.repositories.employee_repository import (
    EmployeeRepository,
    JobRepository,
)
from app.modules.hrm_core.repositories.organization_repository import (
    SettingsRepository,
)
from app.modules.hrm_core.services import document_rules as rules
from app.modules.notifications.services.email_service import EmailService
from app.modules.notifications.services.notification_service import NotificationService
from app.modules.users.services.membership_service import MembershipService
from app.modules.users.services.user_service import UserService

logger = create_logger("hrm")


@dataclass(frozen=True)
class Message:
    title: str
    body: str
    employee_id: UUID
    to: frozenset[UUID]


def _title(document: EmployeeDocument, days_left: int) -> str:
    if days_left < 0:
        when = f"expired on {document.expires_on:%d %b %Y}"
    elif days_left == 0:
        when = "expires today"
    else:
        when = f"expires in {days_left} day{'s' if days_left > 1 else ''}"
    return f"{document.title} {when}"


class ReminderService:
    """Tells HR and the manager that a document of somebody is about to expire."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.documents = DocumentRepository(session)
        self.types = DocumentTypeRepository(session)
        self.reminders = ReminderRepository(session)
        self.employees = EmployeeRepository(session)
        self.jobs = JobRepository(session)
        self.settings = SettingsRepository(session)
        self.members = MembershipService(session)
        self.users = UserService(session)
        self.notifications = NotificationService(session)
        self.email = EmailService(session)

    async def send_due(self, today: date) -> int:
        """For the current tenant. Returns how many documents got a reminder."""
        async with transaction(self.session):
            messages = await self._mark_due(today)
            for message in messages:
                for user_id in message.to:
                    await self.notifications.notify(
                        user_id,
                        type="hrm.document.expiring",
                        title=message.title,
                        body=message.body,
                        data={"employee_id": str(message.employee_id)},
                    )
            by_email = (await self.settings.read()).email_document_reminders
        if by_email:
            await self._send_emails(messages)
        return len(messages)

    async def _mark_due(self, today: date) -> list[Message]:
        kinds = {kind.id: kind for kind in await self.types.list_all()}
        furthest = max(
            (day for kind in kinds.values() for day in kind.reminder_days), default=0
        )
        documents = await self.documents.expiring(
            today - timedelta(days=rules.GRACE_DAYS), today + timedelta(days=furthest)
        )
        if not documents:
            return []
        sent = await self.reminders.sent_for(document.id for document in documents)
        employee_ids = {document.employee_id for document in documents}
        people = await self.employees.many(employee_ids)
        managers = await self._managers(today, employee_ids)
        hr = await self.members.active_users_with(DOCUMENT_MANAGE)
        messages = []
        for document in documents:
            kind = kinds[document.document_type_id]
            days_left = (document.expires_on - today).days
            due = rules.due_reminders(days_left, kind.reminder_days, sent[document.id])
            if not due:
                continue
            for day in due:
                await self.reminders.add(
                    DocumentReminder(document_id=document.id, reminder_day=day)
                )
            person: Employee = people[document.employee_id]
            messages.append(
                Message(
                    title=_title(document, days_left)[:255],
                    body=f"{kind.name} of {person.name} ({person.employee_code})",
                    employee_id=person.id,
                    to=frozenset(hr | managers.get(person.id, set())),
                )
            )
        return messages

    async def _managers(self, today: date, ids: set[UUID]) -> dict[UUID, set[UUID]]:
        """The account of each employee's manager, if there is one that works."""
        jobs = await self.jobs.shown(today, ids)
        leaders = await self.employees.many(
            job.manager_employee_id for job in jobs.values()
        )
        active = await self.members.active_among(
            {leader.user_id for leader in leaders.values()} - {None}
        )
        return {
            employee_id: {leader.user_id}
            for employee_id, job in jobs.items()
            if (leader := leaders.get(job.manager_employee_id))
            and leader.user_id in active
        }

    async def _send_emails(self, messages: list[Message]) -> None:
        users = await self.users.get_many({u for m in messages for u in m.to})
        for message in messages:
            for user_id in message.to:
                user = users[user_id]
                try:
                    await self.email.send(
                        "hrm_document_expiring",
                        user.email,
                        name=user.name,
                        title=message.title,
                        body=message.body,
                        link=f"{settings.WEB_URL}/app/hrm/employees/"
                        f"{message.employee_id}/documents",
                    )
                except Exception as exc:
                    # The others must still get theirs. All of them have it in the app.
                    logger.error("reminder_email_failed", error=type(exc).__name__)
