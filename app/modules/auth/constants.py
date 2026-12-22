from datetime import timedelta
from enum import StrEnum

CODE_TTL = timedelta(minutes=10)
CODE_MAX_ATTEMPTS = 5
INVITE_TTL = timedelta(days=7)
PASSWORD_RESET_TTL = timedelta(hours=1)

# The version of the legal texts that people accept when they join.
LEGAL_VERSION = "2026-12"

# Attempts and window in seconds. These are on top of the limits per IP address.
LOGIN_LIMIT = (10, 15 * 60)
CODE_LIMIT = (20, 60 * 60)
RESEND_LIMIT = (3, 10 * 60)
RESET_LIMIT = (3, 60 * 60)


class LinkPurpose(StrEnum):
    INVITE = "invite"
    PASSWORD_RESET = "password_reset"  # noqa: S105


class ConsentDocument(StrEnum):
    TERMS = "terms"
    PRIVACY = "privacy"
