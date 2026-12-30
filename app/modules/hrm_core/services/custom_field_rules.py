"""Checks the values of the fields that a company defined itself."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from itertools import count
from math import isfinite

from app.core.text import slugify
from app.modules.hrm_core.constants import CustomFieldType

MAX_TEXT = 500


@dataclass(frozen=True)
class FieldRule:
    key: str
    type: CustomFieldType
    options: tuple[str, ...] = ()
    required: bool = False
    archived: bool = False


def _problem(field: FieldRule, value: object) -> str | None:
    match field.type:
        case CustomFieldType.TEXT:
            if not isinstance(value, str) or len(value) > MAX_TEXT:
                return f"Enter text of at most {MAX_TEXT} characters"
        case CustomFieldType.NUMBER:
            # In Python, True is a number as well.
            if (
                isinstance(value, bool)
                or not isinstance(value, int | float)
                or not isfinite(value)
            ):
                return "Enter a number"
        case CustomFieldType.BOOLEAN:
            if not isinstance(value, bool):
                return "Choose yes or no"
        case CustomFieldType.SELECT:
            if value not in field.options:
                return "Choose one of the options"
        case CustomFieldType.DATE:
            try:
                date.fromisoformat(value)
            except TypeError, ValueError:
                return "Enter a date"
    return None


def check(
    values: Mapping[str, object],
    fields: Iterable[FieldRule],
    current: Mapping[str, object],
) -> tuple[dict[str, object], dict[str, str]]:
    """The values to store, and what is wrong by key.

    Archived fields cannot be written, and keep the value they have.
    """
    active = {field.key: field for field in fields if not field.archived}
    clean = {key: value for key, value in current.items() if key not in active}
    errors = {key: "Unknown field" for key in values if key not in active}
    for key, field in active.items():
        value = values.get(key)
        if isinstance(value, str):
            value = value.strip()
        if value is None or value == "":
            if field.required:
                errors[key] = "Required"
        elif problem := _problem(field, value):
            errors[key] = problem
        else:
            clean[key] = value
    return clean, errors


def make_key(label: str, taken: set[str]) -> str:
    base = slugify(label).replace("-", "_")[:40] or "field"
    return next(
        key
        for number in count(1)
        if (key := base if number == 1 else f"{base}_{number}") not in taken
    )
