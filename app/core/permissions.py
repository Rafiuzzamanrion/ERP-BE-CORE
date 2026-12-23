"""Building blocks for code-defined permissions. Each module lists its own."""

from dataclasses import dataclass, field
from enum import StrEnum


class Scope(StrEnum):
    OWN = "own"
    TEAM = "team"
    ALL = "all"

    @property
    def rank(self) -> int:
        return (Scope.OWN, Scope.TEAM, Scope.ALL).index(self)


@dataclass(frozen=True)
class PermissionDef:
    code: str  # module.resource.action
    description: str
    scopes: tuple[Scope, ...] = (Scope.ALL,)
    # Only for the system role of the owner: no custom role, no assignment (ADR-020).
    owner_only: bool = False

    @property
    def module(self) -> str:
        return self.code.split(".")[0]


@dataclass(frozen=True)
class RoleTemplate:
    """A system role that each tenant gets its own read-only copy of."""

    code: str
    name: str
    permissions: dict[str, Scope] = field(default_factory=dict)
    # Created when the tenant gets this module. None means for every tenant.
    module: str | None = None
    requires_two_factor: bool = False


def merge_grants(grants: list[tuple[str, Scope]]) -> dict[str, Scope]:
    """Combine several roles: the widest scope of each permission wins."""
    merged: dict[str, Scope] = {}
    for code, scope in grants:
        if code not in merged or scope.rank > merged[code].rank:
            merged[code] = scope
    return merged


def covers(held: dict[str, Scope], wanted: dict[str, Scope]) -> bool:
    """Whether `held` includes everything in `wanted`, at the same scope or wider."""
    return all(
        code in held and held[code].rank >= scope.rank for code, scope in wanted.items()
    )
