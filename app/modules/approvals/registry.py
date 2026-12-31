"""What other modules tell this one at start-up, so that it never imports them.

`app/startup.py` calls the function of each module that registers something.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date
from typing import Literal, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.approvals.constants import ApproverKind


@dataclass(frozen=True)
class Context:
    """What the conditions of a workflow look at. `amount` is in poisha."""

    employee_id: UUID | None = None
    department_id: UUID | None = None
    branch_id: UUID | None = None
    legal_entity_id: UUID | None = None
    subtype: str | None = None
    amount: int | None = None


@dataclass(frozen=True)
class Fact:
    """One line about the subject. The web app has the text for each `key`."""

    key: str
    value: str | date | None
    before: str | date | None = None
    kind: Literal["text", "date", "employment_type"] = "text"


@dataclass(frozen=True)
class DefaultStep:
    kind: ApproverKind
    # The level of a line manager, or the code of a system role.
    level: int | None = None
    role: str | None = None


@dataclass(frozen=True)
class SubjectType:
    """Something that needs approval, for example "hrm.lifecycle.promotion"."""

    code: str
    name: str
    module: str
    # Whoever holds this for everybody sees all requests of this type.
    reader_permission: str
    facts: Callable[[AsyncSession, UUID], Awaitable[list[Fact]]]
    default_steps: tuple[DefaultStep, ...]


@dataclass(frozen=True)
class Person:
    """An employee as an approver chain sees them. Accounts, not employee ids."""

    user_id: UUID | None
    # The line manager, their manager, and so on. None where there is no account.
    managers: tuple[UUID | None, ...]
    department_head: UUID | None
    context: Context


class Directory(Protocol):
    async def __call__(
        self, session: AsyncSession, employee_id: UUID
    ) -> Person | None: ...


_subject_types: dict[str, SubjectType] = {}
_directory: Directory | None = None


def register_subject_type(subject_type: SubjectType) -> None:
    _subject_types[subject_type.code] = subject_type


def register_directory(directory: Directory) -> None:
    global _directory
    _directory = directory


def subject_types(modules: set[str]) -> list[SubjectType]:
    return [kind for kind in _subject_types.values() if kind.module in modules]


def subject_type(code: str) -> SubjectType | None:
    return _subject_types.get(code)


async def find_person(session: AsyncSession, employee_id: UUID | None) -> Person | None:
    if employee_id is None or _directory is None:
        return None
    return await _directory(session, employee_id)
