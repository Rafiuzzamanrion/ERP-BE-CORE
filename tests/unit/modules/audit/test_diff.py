from datetime import UTC, datetime
from uuid import UUID

from app.core.permissions import Scope
from app.modules.audit.services.audit_service import REDACTED, build_diff


def test_only_changes_are_kept():
    assert build_diff({"a": 1, "b": 2}, {"a": 1, "b": 3}) == {
        "b": {"before": 2, "after": 3}
    }
    assert build_diff(None, None) == {}


def test_secrets_are_removed_at_any_depth():
    diff = build_diff(
        {"password_hash": "old", "settings": {"api_token": "x", "setting": "kept"}},
        {"password_hash": "new", "settings": {}, "owner_nid": None},
    )
    assert diff["password_hash"] == {"before": REDACTED, "after": REDACTED}
    assert diff["settings"]["before"] == {"api_token": REDACTED, "setting": "kept"}


def test_values_become_json():
    moment = datetime(2026, 1, 1, tzinfo=UTC)
    diff = build_diff(None, {"a": UUID(int=1), "b": moment, "c": Scope.ALL, "d": {"x"}})
    assert [diff[name]["after"] for name in "abcd"] == [
        "00000000-0000-0000-0000-000000000001",
        "2026-01-01 00:00:00+00:00",
        "all",
        ["x"],
    ]
