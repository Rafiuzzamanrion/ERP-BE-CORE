"""Who has to approve something. Pure functions: ids in, ids out."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Protocol
from uuid import UUID

from app.modules.approvals.constants import StepMode, TaskStatus
from app.modules.approvals.registry import Context


class NoWorkflow(ValueError):
    """Nothing says who approves this. It must never count as approved."""


class NoApprover(ValueError):
    """Everybody who could approve this is part of it."""


class Workflow(Protocol):
    id: UUID
    active: bool
    priority: int
    is_default: bool
    conditions: dict


class Delegation(Protocol):
    user_id: UUID
    delegate_user_id: UUID
    starts_on: date
    ends_on: date
    subject_types: list


@dataclass(frozen=True)
class Assignment:
    approver_id: UUID
    on_behalf_of: UUID | None = None


# The condition of a workflow, and the part of the context that must be in it.
_LISTS = {
    "department_ids": "department_id",
    "branch_ids": "branch_id",
    "legal_entity_ids": "legal_entity_id",
    "subtypes": "subtype",
}


def matches(conditions: dict, context: Context) -> bool:
    """A condition that is empty or left out matches everything."""
    for name, part in _LISTS.items():
        if (wanted := conditions.get(name)) and str(
            getattr(context, part)
        ) not in wanted:
            return False
    lowest, highest = conditions.get("amount_min"), conditions.get("amount_max")
    if lowest is None and highest is None:
        return True
    return (
        context.amount is not None
        and (lowest is None or context.amount >= lowest)
        and (highest is None or context.amount <= highest)
    )


def pick[W: Workflow](workflows: Iterable[W], context: Context) -> W:
    active = [workflow for workflow in workflows if workflow.active]
    matching = [
        workflow
        for workflow in active
        if not workflow.is_default and matches(workflow.conditions, context)
    ]
    if matching:
        return min(matching, key=lambda workflow: (-workflow.priority, workflow.id))
    for workflow in active:
        if workflow.is_default:
            return workflow
    raise NoWorkflow


def assign(
    groups: Iterable[Sequence[UUID]],
    *,
    excluded: set[UUID],
    delegates: Mapping[UUID, UUID],
) -> list[Assignment]:
    """The first group with somebody who may decide. `excluded` never may."""
    for group in groups:
        allowed = [user_id for user_id in group if user_id not in excluded]
        assignments: dict[UUID, Assignment] = {}
        for user_id in allowed:
            delegate = delegates.get(user_id)
            if delegate is None or delegate in excluded:
                assignments[user_id] = Assignment(user_id)
            elif delegate not in allowed:
                assignments.setdefault(delegate, Assignment(delegate, user_id))
        # A delegate who is an approver as well decides for themselves.
        if assignments or allowed:
            for user_id in allowed:
                delegate = delegates.get(user_id)
                if delegate in allowed and delegate not in assignments:
                    assignments[delegate] = Assignment(delegate)
            return list(assignments.values())
    raise NoApprover


def is_step_done(mode: StepMode, statuses: Sequence[TaskStatus]) -> bool:
    """After an approval. A rejection ends the whole request."""
    if TaskStatus.APPROVED not in statuses:
        return False
    return mode is StepMode.ANY_ONE or TaskStatus.OPEN not in statuses


def is_older_than(moment: datetime, hours: int, now: datetime) -> bool:
    """Calendar hours. Working days follow with the holidays (HRM-2)."""
    return now - moment >= timedelta(hours=hours)


def delegates_on(
    delegations: Iterable[Delegation], day: date, subject_type: str
) -> dict[UUID, UUID]:
    return {
        row.user_id: row.delegate_user_id
        for row in delegations
        if row.starts_on <= day <= row.ends_on
        and (not row.subject_types or subject_type in row.subject_types)
    }


def overlaps(one: Delegation, other: Delegation) -> bool:
    """Whether both would name a delegate for the same request."""
    share_a_type = (
        not one.subject_types
        or not other.subject_types
        or bool(set(one.subject_types) & set(other.subject_types))
    )
    return (
        share_a_type
        and one.starts_on <= other.ends_on
        and other.starts_on <= one.ends_on
    )
