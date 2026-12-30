"""Who reports to whom. Also used for the tree of departments."""

from collections import defaultdict
from collections.abc import Hashable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Line[K: Hashable]:
    """Somebody's manager during some days."""

    employee: K
    manager: K | None
    start: date
    end: date | None

    def covers(self, day: date) -> bool:
        return self.start <= day and (self.end is None or self.end >= day)


def team_of[K: Hashable](leader: K, managers: Mapping[K, K | None]) -> set[K]:
    """The leader and everybody below, however deep. Ends even if the data has a loop."""
    reports = defaultdict(list)
    for employee, manager in managers.items():
        reports[manager].append(employee)
    team, waiting = {leader}, [leader]
    while waiting:
        for employee in reports[waiting.pop()]:
            if employee not in team:
                team.add(employee)
                waiting.append(employee)
    return team


def leads_to[K: Hashable](
    start: K | None, target: K, parents: Mapping[K, K | None]
) -> bool:
    """Whether going up from `start` reaches `target`."""
    seen = set()
    while start is not None and start not in seen:
        if start == target:
            return True
        seen.add(start)
        start = parents.get(start)
    return False


def makes_a_loop[K: Hashable](
    lines: Iterable[Line[K]],
    employee: K,
    manager: K | None,
    start: date,
    end: date | None,
) -> bool:
    """Whether this manager would, on any of these days, report to the employee."""
    others = [line for line in lines if line.employee != employee]
    # Between these days nobody's manager changes.
    days = {start} | {
        line.start
        for line in others
        if line.start > start and (end is None or line.start <= end)
    }
    return any(
        leads_to(
            manager,
            employee,
            {line.employee: line.manager for line in others if line.covers(day)},
        )
        for day in days
    )
