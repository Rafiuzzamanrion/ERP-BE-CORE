from datetime import date, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import transaction
from app.modules.hrm_core.constants import LIFECYCLE_MANAGE, DueKind
from app.modules.hrm_core.models.lifecycle_model import LifecycleReminder
from app.modules.hrm_core.repositories.lifecycle_repository import (
    LifecycleReminderRepository,
    LifecycleRepository,
)
from app.modules.hrm_core.repositories.organization_repository import (
    SettingsRepository,
)
from app.modules.hrm_core.schemas.lifecycle_schema import DueQuery
from app.modules.hrm_core.services.document_rules import due_reminders
from app.modules.hrm_core.services.lifecycle_service import due_dates
from app.modules.hrm_core.services.reporting_service import ReportingService
from app.modules.notifications.services.notification_service import NotificationService
from app.modules.users.services.membership_service import MembershipService

WHAT = {DueKind.CONFIRMATION: "Probation", DueKind.CONTRACT: "The contract"}


class DueReminderService:
    """Tells HR and the manager that a probation or a contract is about to end."""

    def __init__(self, session: AsyncSession):
        self.session = session
        self.actions = LifecycleRepository(session)
        self.reminders = LifecycleReminderRepository(session)
        self.settings = SettingsRepository(session)
        self.reporting = ReportingService(session)
        self.members = MembershipService(session)
        self.notifications = NotificationService(session)

    async def send_due(self, today: date) -> int:
        """For the current tenant. A second run on the same day sends nothing."""
        async with transaction(self.session):
            settings = await self.settings.lock()
            days = {
                DueKind.CONFIRMATION: settings.confirmation_reminder_days,
                DueKind.CONTRACT: settings.contract_reminder_days,
            }
            furthest = max((d for kind in days.values() for d in kind), default=0)
            until = today + timedelta(days=furthest)
            people = await self.actions.employees_with_end(
                until, today, DueQuery(), None
            )
            sent = await self.reminders.sent({person.id for person in people})
            hr = await self.members.active_users_with(LIFECYCLE_MANAGE)
            count = 0
            for person in people:
                for kind, due_on in due_dates(person, until):
                    key = (person.id, kind, due_on)
                    due = due_reminders(
                        (due_on - today).days,
                        days[kind],
                        {day for *start, day in sent if tuple(start) == key},
                    )
                    if not due:
                        continue
                    for day in due:
                        await self.reminders.add(
                            LifecycleReminder(
                                employee_id=person.id,
                                kind=kind,
                                due_on=due_on,
                                reminder_day=day,
                            )
                        )
                    chain = await self.reporting.approval_chain(person.id)
                    managers = await self.members.active_among(
                        set(chain.managers[:1]) - {None}
                    )
                    for user_id in (hr | managers) - {person.user_id}:
                        await self.notifications.notify(
                            user_id,
                            type=f"hrm.{kind.value}.due",
                            title=f"{WHAT[kind]} of {person.name} ends on"
                            f" {due_on:%d %b %Y}"[:255],
                            data={"employee_id": str(person.id)},
                        )
                    count += 1
        return count
