from calendar import monthrange
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo, available_timezones

BUSINESS_TIMEZONE = "Asia/Dhaka"


def utcnow() -> datetime:
    return datetime.now(UTC)


def to_timezone(value: datetime, name: str = BUSINESS_TIMEZONE) -> datetime:
    return value.astimezone(ZoneInfo(name))


def today(name: str = BUSINESS_TIMEZONE) -> date:
    """The date on the calendar there. In UTC it can still be yesterday."""
    return to_timezone(utcnow(), name).date()


def add_months(day: date, months: int) -> date:
    """The same day of a later month, or its last day if that month is shorter."""
    years, month = divmod(day.month - 1 + months, 12)
    year, month = day.year + years, month + 1
    return date(year, month, min(day.day, monthrange(year, month)[1]))


def is_timezone(name: str) -> bool:
    return name in available_timezones()
