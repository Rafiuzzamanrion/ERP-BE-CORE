"""Nothing that history points to is deleted. It is archived, once nobody needs it."""

from datetime import datetime, timedelta

MISTAKE_WINDOW = timedelta(hours=24)


def in_use(usage: dict[str, int]) -> dict[str, int]:
    """What still needs the record. Empty means that it can be archived."""
    return {name: number for name, number in usage.items() if number}


def can_delete(created_at: datetime, now: datetime, *, has_documents: bool) -> bool:
    """An employee added by mistake can be deleted for a day, while there are no files."""
    return not has_documents and now - created_at < MISTAKE_WINDOW
