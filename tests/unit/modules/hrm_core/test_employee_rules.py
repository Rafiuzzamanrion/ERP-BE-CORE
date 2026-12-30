from datetime import UTC, date, datetime, timedelta

import pytest

from app.modules.hrm_core.constants import CustomFieldType
from app.modules.hrm_core.services import (
    archive_rules,
    custom_field_rules,
    employee_code_rules,
    personal_number_rules,
)
from app.modules.hrm_core.services.custom_field_rules import FieldRule

JOINED = date(2026, 12, 30)


@pytest.mark.parametrize(
    ("pattern", "number", "code"),
    [
        ("EMP-{seq:04}", 7, "EMP-0007"),
        ("EMP-{seq:04}", 12345, "EMP-12345"),
        ("{seq}", 7, "7"),
        ("SQ/{year}/{seq:03}", 7, "SQ/2026/007"),
    ],
)
def test_codes_follow_the_pattern(pattern, number, code):
    employee_code_rules.check_pattern(pattern)
    assert employee_code_rules.render(pattern, number, JOINED) == code


@pytest.mark.parametrize(
    "pattern",
    [
        "",
        "EMP",
        "{seq}{seq}",
        "EMP {seq}",
        "{seq:4}",
        "{seq:09}",
        "{name}-{seq}",
        "{seq",
        "{seq.__class__}",
    ],
)
def test_other_patterns_are_refused(pattern):
    with pytest.raises(ValueError, match="pattern"):
        employee_code_rules.check_pattern(pattern)


def test_only_the_end_of_a_number_is_shown():
    assert personal_number_rules.mask("1234567890") == "•••• 7890"
    assert personal_number_rules.mask("AB12") == "••••"
    assert personal_number_rules.mask(None) is None


@pytest.mark.parametrize(
    ("kind", "value", "stored"),
    [
        ("nid", "199 000 0001", "1990000001"),
        ("nid", "1990-0000-00001", "1990000000001"),
        ("tin", "000000000012", "000000000012"),
        ("bin", "000000001-0101", "0000000010101"),
        ("passport_number", " a0 1234567 ", "A01234567"),
    ],
)
def test_numbers_are_stored_one_way(kind, value, stored):
    assert personal_number_rules.clean(kind, value) == stored


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        ("nid", "123"),
        ("nid", "12345678901"),
        ("nid", "১২৩৪৫৬৭৮৯০"),
        ("tin", "1"),
        ("bin", "x"),
        ("passport_number", "A 1"),
    ],
)
def test_impossible_numbers_are_refused(kind, value):
    with pytest.raises(ValueError, match="Enter"):
        personal_number_rules.clean(kind, value)


def rule(key="size", kind=CustomFieldType.TEXT, **values) -> FieldRule:
    return FieldRule(key=key, type=kind, **values)


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        (CustomFieldType.TEXT, "M"),
        (CustomFieldType.NUMBER, 4),
        (CustomFieldType.NUMBER, 4.5),
        (CustomFieldType.DATE, "2026-02-28"),
        (CustomFieldType.BOOLEAN, False),
        (CustomFieldType.SELECT, "M"),
    ],
)
def test_custom_values_of_the_right_type(kind, value):
    fields = [rule(kind=kind, options=("M", "L"), required=True)]
    assert custom_field_rules.check({"size": value}, fields, {}) == (
        {"size": value},
        {},
    )


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        (CustomFieldType.TEXT, 4),
        (CustomFieldType.TEXT, "x" * 501),
        (CustomFieldType.NUMBER, "4"),
        (CustomFieldType.NUMBER, True),
        (CustomFieldType.NUMBER, float("nan")),
        (CustomFieldType.DATE, "2026-02-30"),
        (CustomFieldType.DATE, 20260228),
        (CustomFieldType.BOOLEAN, "yes"),
        (CustomFieldType.SELECT, "XXL"),
    ],
)
def test_custom_values_of_the_wrong_type(kind, value):
    clean, errors = custom_field_rules.check(
        {"size": value}, [rule(kind=kind, options=("M", "L"))], {}
    )
    assert (clean, list(errors)) == ({}, ["size"])


def test_empty_and_unknown_custom_values():
    fields = [rule("size", required=True), rule("note")]
    clean, errors = custom_field_rules.check(
        {"size": " ", "note": "", "x": 1}, fields, {}
    )
    assert clean == {}
    assert set(errors) == {"size", "x"}


def test_values_of_an_archived_field_stay():
    fields = [rule("size"), rule("old", archived=True, required=True)]
    clean, errors = custom_field_rules.check(
        {"size": "M"}, fields, {"old": "x", "size": "S"}
    )
    assert (clean, errors) == ({"size": "M", "old": "x"}, {})
    _, errors = custom_field_rules.check({"old": "y"}, fields, {})
    assert set(errors) == {"old"}


def test_a_custom_field_gets_a_key_that_is_free():
    make = custom_field_rules.make_key
    assert make("T-shirt size", set()) == "t_shirt_size"
    assert make("T-shirt size", {"t_shirt_size"}) == "t_shirt_size_2"
    assert make("রক্ত", set()) == "field"


def test_only_what_is_used_stands_in_the_way():
    assert archive_rules.in_use({"employees": 0, "departments": 0}) == {}
    assert archive_rules.in_use({"employees": 2, "departments": 0}) == {"employees": 2}


def test_a_mistake_can_be_deleted_for_a_day():
    now = datetime(2026, 12, 30, tzinfo=UTC)
    can = archive_rules.can_delete
    assert can(now - timedelta(hours=23), now, has_documents=False)
    assert not can(now - timedelta(hours=23), now, has_documents=True)
    assert not can(now - timedelta(hours=24), now, has_documents=False)
