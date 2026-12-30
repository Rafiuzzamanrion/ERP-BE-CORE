import io
import zipfile
from datetime import date, timedelta

import pytest

from app.modules.hrm_core.constants import ExpiryState
from app.modules.hrm_core.services import document_rules as rules

TODAY = date(2026, 12, 30)


def office_file(*names: str) -> bytes:
    file = io.BytesIO()
    with zipfile.ZipFile(file, "w") as archive:
        for name in names:
            archive.writestr(name, "x")
    return file.getvalue()


DOCX = office_file("[Content_Types].xml", "word/document.xml")


@pytest.mark.parametrize(
    ("content", "extension"),
    [
        (b"%PDF-1.7\n", "pdf"),
        (b"\xff\xd8\xff\xe0", "jpg"),
        (b"\x89PNG\r\n\x1a\n", "png"),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "webp"),
        (DOCX, "docx"),
    ],
)
def test_the_type_comes_from_the_bytes(content, extension):
    assert rules.type_of(content).extension == extension


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"MZ\x90\x00",
        b"<svg xmlns='http://www.w3.org/2000/svg'/>",
        b"<html>%PDF-",
        b"PK\x03\x04 broken",
        office_file("xl/workbook.xml"),
        office_file("[Content_Types].xml", "word/document.xml", "word/vbaProject.bin"),
    ],
)
def test_other_files_are_refused(content):
    assert rules.type_of(content) is None


@pytest.mark.parametrize(
    ("name", "saved"),
    [
        ("nid front.PDF", "nid front.pdf"),
        ("C:\\Users\\me\\nid.exe", "nid.pdf"),
        ("../../etc/passwd", "passwd.pdf"),
        ('a"b\r\nSet-Cookie: x.pdf', "abSet-Cookie x.pdf"),
        ("", "document.pdf"),
        ("জাতীয় পরিচয়পত্র.pdf", "জাতীয় পরিচয়পত্র.pdf"),
    ],
)
def test_file_names_are_cleaned(name, saved):
    assert rules.file_name(name, "pdf") == saved


@pytest.mark.parametrize(
    ("days", "state"),
    [
        (None, ExpiryState.NONE),
        (-1, ExpiryState.EXPIRED),
        (0, ExpiryState.EXPIRING),
        (30, ExpiryState.EXPIRING),
        (31, ExpiryState.VALID),
    ],
)
def test_expiry(days, state):
    expires = None if days is None else TODAY + timedelta(days=days)
    assert rules.expiry(expires, TODAY, [30, 7, 0]) == (state, days)


@pytest.mark.parametrize(
    ("days_left", "sent", "due"),
    [
        (31, set(), []),
        (30, set(), [30]),
        (30, {30}, []),
        (20, {30}, []),
        (7, {30}, [7]),
        # The worker was down, or the file came late: one message, not two.
        (5, set(), [30, 7]),
        (0, {30, 7}, [0]),
        (-2, {30, 7}, [0]),
        (-8, set(), []),
    ],
)
def test_which_reminders_are_due(days_left, sent, due):
    assert rules.due_reminders(days_left, [30, 7, 0], sent) == due
