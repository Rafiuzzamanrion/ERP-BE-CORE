"""What HRM tells the approvals module about its people and its subjects."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.approvals.constants import ApproverKind
from app.modules.approvals.registry import (
    DefaultStep,
    Fact,
    Person,
    SubjectType,
    register_directory,
    register_subject_type,
)
from app.modules.hrm_core.constants import LIFECYCLE_READ, MODULE, LifecycleType
from app.modules.hrm_core.services.lifecycle_service import (
    NAMES,
    SUBJECT_PREFIX,
    LifecycleService,
)
from app.modules.hrm_core.services.reporting_service import ReportingService

DEFAULT_STEPS = (
    DefaultStep(ApproverKind.LINE_MANAGER, level=1),
    DefaultStep(ApproverKind.ROLE, role="hr_manager"),
)


async def find_person(session: AsyncSession, employee_id: UUID) -> Person | None:
    return await ReportingService(session).approval_chain(employee_id)


async def lifecycle_facts(session: AsyncSession, action_id: UUID) -> list[Fact]:
    return await LifecycleService(session).facts(action_id)


def register() -> None:
    register_directory(find_person)
    for kind in LifecycleType:
        register_subject_type(
            SubjectType(
                code=SUBJECT_PREFIX + kind,
                name=NAMES[kind],
                module=MODULE,
                reader_permission=LIFECYCLE_READ,
                facts=lifecycle_facts,
                default_steps=DEFAULT_STEPS,
            )
        )
