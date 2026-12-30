"""Numbers that identify a person or a company. Stored encrypted, shown masked."""

import re

HIDDEN = "••••"

# Without spaces and dashes. ASCII digits only: two ways to write one number would
# have two blind indexes.
_FORMATS = {
    "nid": (r"[0-9]{10}|[0-9]{13}|[0-9]{17}", "Enter an NID of 10, 13 or 17 digits"),
    "tin": (r"[0-9]{12}", "Enter a TIN of 12 digits"),
    "bin": (r"[0-9]{9,13}", "Enter a BIN of 9 to 13 digits"),
    "passport_number": (r"[A-Z0-9]{6,15}", "Enter a valid passport number"),
}


def squeeze(value: str) -> str:
    return re.sub(r"[\s-]", "", value).upper()


def clean(kind: str, value: str) -> str:
    value = squeeze(value)
    pattern, message = _FORMATS[kind]
    if not re.fullmatch(pattern, value):
        raise ValueError(message)
    return value


def mask(value: str | None) -> str | None:
    if value is None:
        return None
    return f"{HIDDEN} {value[-4:]}" if len(value) > 4 else HIDDEN
