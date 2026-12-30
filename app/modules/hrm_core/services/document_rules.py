"""Which files are accepted, and when a document is about to expire."""

import io
import re
import zipfile
from dataclasses import dataclass
from datetime import date

from app.modules.hrm_core.constants import ExpiryState

# A document that expired longer ago gets no reminder any more.
GRACE_DAYS = 7


@dataclass(frozen=True)
class FileType:
    extension: str
    content_type: str
    can_preview: bool


PDF = FileType("pdf", "application/pdf", True)
JPG = FileType("jpg", "image/jpeg", True)
PNG = FileType("png", "image/png", True)
WEBP = FileType("webp", "image/webp", True)
DOCX = FileType(
    "docx",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    False,
)
PREVIEWED = frozenset(t.content_type for t in (PDF, JPG, PNG, WEBP))


def _is_docx(content: bytes) -> bool:
    """Reads the list of names only, so a zip bomb does no harm."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = set(archive.namelist())
    except zipfile.BadZipFile:
        return False
    return "word/document.xml" in names and not any(
        name.lower().endswith("vbaproject.bin") for name in names
    )


def type_of(content: bytes) -> FileType | None:
    """By its bytes, because the name and type are whatever the sender says."""
    if content.startswith(b"%PDF-"):
        return PDF
    if content.startswith(b"\xff\xd8\xff"):
        return JPG
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return PNG
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return WEBP
    if content.startswith(b"PK\x03\x04") and _is_docx(content):
        return DOCX
    return None


def file_name(name: str, extension: str) -> str:
    """The sender's name for the file, safe in a header, with the real extension."""
    name = re.split(r"[/\\]", name)[-1]
    name = re.sub(r'[\x00-\x1f\x7f"<>|:*?;%]', "", name)
    stem = name.rsplit(".", 1)[0].strip(" .")
    return f"{stem[:100] or 'document'}.{extension}"


def expiry(
    expires_on: date | None, today: date, reminder_days: list[int]
) -> tuple[ExpiryState, int | None]:
    """The state, and the days that are left."""
    if expires_on is None:
        return ExpiryState.NONE, None
    left = (expires_on - today).days
    if left < 0:
        return ExpiryState.EXPIRED, left
    if left <= max(reminder_days, default=0):
        return ExpiryState.EXPIRING, left
    return ExpiryState.VALID, left


def due_reminders(
    days_left: int, reminder_days: list[int], sent: set[int]
) -> list[int]:
    """The reminder days that have come. All of them together make one message.

    If the job missed a day, or the file was added late, the next run catches up.
    """
    if days_left < -GRACE_DAYS:
        return []
    return [day for day in reminder_days if days_left <= day and day not in sent]
