from datetime import UTC, datetime
from zoneinfo import ZoneInfo, available_timezones

BUSINESS_TIMEZONE = "Asia/Dhaka"


def utcnow() -> datetime:
    return datetime.now(UTC)


def to_timezone(value: datetime, name: str = BUSINESS_TIMEZONE) -> datetime:
    return value.astimezone(ZoneInfo(name))


def is_timezone(name: str) -> bool:
    return name in available_timezones()
