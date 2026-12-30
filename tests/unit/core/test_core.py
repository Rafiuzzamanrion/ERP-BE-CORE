from base64 import urlsafe_b64encode
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from pydantic import TypeAdapter, ValidationError

from app.core import crypto, sentry
from app.core.config import Environment, Settings, settings
from app.core.context import get_context, set_context
from app.core.csv import build_csv
from app.core.html import sanitize_html
from app.core.logger import setup_logging
from app.core.permissions import Scope, covers, merge_grants
from app.core.security import codes_match, hash_code, hash_password, verify_password
from app.core.text import slugify
from app.core.timezone import to_timezone
from app.core.types import Email, NewPassword, Phone

REAL_KEY = urlsafe_b64encode(b"k" * 32).decode()
PRODUCTION = {
    "ENVIRONMENT": "production",
    "JWT_SECRET": "x" * 32,
    "FIELD_ENCRYPTION_KEYS": REAL_KEY,
    "BLIND_INDEX_KEY": "y" * 32,
    "EMAIL_PROVIDER": "resend",
    "RESEND_API_KEY": "key",
}


def test_production_settings_are_accepted():
    assert Settings(**PRODUCTION).is_deployed


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"JWT_SECRET": "short"}, "at least 32"),
        ({"JWT_SECRET": "dev-only-" + "x" * 32}, "Development secrets"),
        (
            {"FIELD_ENCRYPTION_KEYS": settings.FIELD_ENCRYPTION_KEYS},
            "Development secrets",
        ),
        ({"FIELD_ENCRYPTION_KEYS": ""}, "32-byte"),
        ({"BLIND_INDEX_KEY": "short"}, "BLIND_INDEX_KEY"),
        ({"BLIND_INDEX_KEY": "dev-only-" + "x" * 32}, "Development secrets"),
        ({"DOCUMENT_MAX_BYTES": 11 * 1024 * 1024}, "MAX_BODY_BYTES"),
        ({"FIELD_ENCRYPTION_KEYS": "c2hvcnQ="}, "32-byte"),
        ({"FIELD_ENCRYPTION_KEYS": "x"}, "base64"),
        ({"EMAIL_PROVIDER": "smtp"}, "must be resend"),
        ({"RESEND_API_KEY": ""}, "RESEND_API_KEY"),
        ({"ENVIRONMENT": "prod"}, "ENVIRONMENT"),
    ],
)
def test_unsafe_settings_stop_the_app(changes, message):
    with pytest.raises(ValidationError, match=message):
        Settings(**(PRODUCTION | changes))


@pytest.mark.parametrize(
    ("text", "slug"),
    [
        ("Padma Traders Ltd.", "padma-traders-ltd"),
        ("  Café -- & Co  ", "cafe-co"),
        ("পদ্মা", ""),
    ],
)
def test_slugify(text, slug):
    assert slugify(text) == slug


def test_email():
    adapter = TypeAdapter(Email)
    assert adapter.validate_python(" A.B@Example.COM ") == "a.b@example.com"
    for bad in ("a", "a@b", "a b@c.com", "a@b@c.com", "@b.com"):
        with pytest.raises(ValidationError):
            adapter.validate_python(bad)


def test_phone():
    adapter = TypeAdapter(Phone)
    assert adapter.validate_python("01712-345678") == "+8801712345678"
    assert adapter.validate_python("+44 20 7946 0958") == "+442079460958"
    for bad in ("hello", "123"):
        with pytest.raises(ValidationError):
            adapter.validate_python(bad)


async def test_passwords():
    with pytest.raises(ValidationError, match="72 bytes"):
        TypeAdapter(NewPassword).validate_python("পাসওয়ার্ড" * 5)
    hashed = await hash_password("p" * 72)
    assert await verify_password("p" * 72, hashed)
    assert not await verify_password("p" * 73, hashed)
    assert not await verify_password("anything", None)


def test_codes_are_bound_to_their_challenge():
    first, second = uuid4(), uuid4()
    hashed = hash_code("123456", first)
    assert codes_match("123456", first, hashed)
    assert not codes_match("123456", second, hashed)


def test_field_encryption(monkeypatch):
    column = crypto.EncryptedString()
    stored = column.process_bind_param("1990123456789", None)
    assert "1990" not in stored
    assert column.process_result_value(stored, None) == "1990123456789"
    assert column.process_bind_param(None, None) is None
    assert column.process_result_value(None, None) is None

    # After adding a new key in front, old values are still readable.
    keys = f"{REAL_KEY},{settings.FIELD_ENCRYPTION_KEYS}"
    monkeypatch.setattr(settings, "FIELD_ENCRYPTION_KEYS", keys)
    crypto._fernet.cache_clear()
    assert crypto.decrypt(stored) == "1990123456789"
    crypto._fernet.cache_clear()


def test_a_blind_index_finds_equal_values_without_showing_them():
    a, b = uuid4(), uuid4()
    index = crypto.blind_index("nid", "1234567890", a)
    assert index == crypto.blind_index("nid", "1234567890", a)
    assert len(index) == 64
    assert "1234567890" not in index
    others = {
        crypto.blind_index("nid", "1234567891", a),
        crypto.blind_index("passport_number", "1234567890", a),
        # So two companies cannot find out that they know the same person.
        crypto.blind_index("nid", "1234567890", b),
    }
    assert index not in others
    assert len(others) == 3


def test_csv_opens_in_excel_and_runs_nothing():
    file = build_csv(
        ["Name", "Phone"],
        [["রহিম, মিয়া", "+8801700000000"], ["=1+1", None], ["@x", date(2026, 1, 2)]],
    )
    assert file.startswith("\ufeff".encode())
    assert file.decode("utf-8-sig").splitlines() == [
        "Name,Phone",
        '"রহিম, মিয়া",+8801700000000',
        "'=1+1,",
        "'@x,2026-01-02",
    ]


def test_the_widest_scope_wins():
    grants = [("a", Scope.OWN), ("a", Scope.ALL), ("a", Scope.TEAM), ("b", Scope.OWN)]
    assert merge_grants(grants) == {"a": Scope.ALL, "b": Scope.OWN}


def test_covers():
    held = {"a": Scope.TEAM}
    assert covers(held, {"a": Scope.OWN})
    assert not covers(held, {"a": Scope.ALL})
    assert not covers(held, {"b": Scope.OWN})


def test_small_helpers():
    assert sanitize_html("<b>a</b><script>x</script>") == "<b>a</b>"
    moment = datetime(2026, 1, 1, 20, tzinfo=UTC)
    assert to_timezone(moment).hour == 2
    set_context(None)
    assert get_context() is get_context()


def test_sentry_gets_no_personal_data(monkeypatch):
    event = {
        "user": {"email": "a@b.com"},
        "request": {
            "data": {"password": "x"},
            "cookies": "x",
            "query_string": "email=a",
            "headers": {"Authorization": "x", "Accept": "json"},
        },
    }
    assert sentry.scrub(event) == {"request": {"headers": {"Accept": "json"}}}

    started = {}
    monkeypatch.setattr(sentry.sentry_sdk, "init", lambda **kw: started.update(kw))
    sentry.init_sentry()
    assert started == {}
    monkeypatch.setattr(settings, "SENTRY_DSN", "https://x@example.com/1")
    sentry.init_sentry()
    assert started["send_default_pii"] is False
    assert started["before_send"] is sentry.scrub


def test_logging_in_development(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", Environment.DEVELOPMENT)
    setup_logging()
    monkeypatch.undo()
    setup_logging()
