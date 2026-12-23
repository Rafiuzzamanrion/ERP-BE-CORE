"""Validated field types shared by every module's schemas."""

import re
from typing import Annotated, Literal

import phonenumbers
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from app.core.timezone import is_timezone

DEFAULT_PHONE_REGION = "BD"
_EMAIL = re.compile(r"[^@\s]+@[a-z0-9-]+(\.[a-z0-9-]+)+")


def normalize_email(value: str) -> str:
    value = value.strip().lower()
    if not _EMAIL.fullmatch(value):
        raise ValueError("Enter a valid email address")
    return value


def normalize_phone(value: str) -> str:
    """Return the number as E.164. Numbers without a country code are Bangladeshi."""
    try:
        number = phonenumbers.parse(value, DEFAULT_PHONE_REGION)
    except phonenumbers.NumberParseException:
        raise ValueError("Enter a valid phone number") from None
    if not phonenumbers.is_valid_number(number):
        raise ValueError("Enter a valid phone number")
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)


def _check_password(value: str) -> str:
    # bcrypt reads at most 72 bytes.
    if len(value.encode()) > 72:
        raise ValueError("Password must be at most 72 bytes")
    return value


def _check_timezone(value: str) -> str:
    if not is_timezone(value):
        raise ValueError("Unknown time zone")
    return value


Email = Annotated[str, Field(max_length=254), AfterValidator(normalize_email)]
Phone = Annotated[str, Field(max_length=32), AfterValidator(normalize_phone)]
NewPassword = Annotated[str, Field(min_length=10), AfterValidator(_check_password)]
TimezoneName = Annotated[str, Field(max_length=64), AfterValidator(_check_timezone)]
# Bangla follows once it is translated (ADR-017).
Locale = Literal["en"]
Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)
]


class InputModel(BaseModel):
    """Base for request bodies: unknown fields are an error."""

    model_config = ConfigDict(extra="forbid")


class PublicModel(BaseModel):
    """Base for response bodies built from ORM models."""

    model_config = ConfigDict(from_attributes=True)
