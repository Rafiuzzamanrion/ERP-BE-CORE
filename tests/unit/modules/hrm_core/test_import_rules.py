import io
from datetime import date, datetime
from uuid import uuid4

import pytest
from openpyxl import Workbook, load_workbook

from app.core.excel import InvalidSheetError, read_table
from app.modules.hrm_core.constants import CustomFieldType
from app.modules.hrm_core.services import import_rules as rules
from app.modules.hrm_core.services.custom_field_rules import FieldRule
from app.modules.hrm_core.services.import_columns import all_columns
from app.modules.hrm_core.services.import_template import Codes, build_template

TODAY = date(2026, 6, 1)
BRANCH, ENTITY, DEPARTMENT, DESIGNATION, BOSS = (uuid4() for _ in range(5))
FIELDS = [
    FieldRule("shirt", CustomFieldType.SELECT, ("S", "M"), required=True),
    FieldRule("height", CustomFieldType.NUMBER),
    FieldRule("driver", CustomFieldType.BOOLEAN),
    FieldRule("since", CustomFieldType.DATE),
    FieldRule("old", CustomFieldType.TEXT, archived=True),
]
LABELS = {"shirt": "Shirt", "height": "Height", "driver": "Driver", "since": "Since"}
COLUMNS = all_columns(FIELDS, LABELS)
GOOD = {
    "first_name": "Rahim",
    "join_date": "2026-01-01",
    "status": "Active",
    "employment_type": "Part time",
    "branch": "DHK",
    "department": "engineering",
    "designation": "Engineer",
    "custom.shirt": "M",
}
LOOKUPS = rules.Lookups(
    refs={
        "branch": {"dhk": BRANCH, "dhaka": BRANCH},
        "department": {"eng": DEPARTMENT, "engineering": DEPARTMENT},
        "designation": {"engineer": DESIGNATION},
        "grade": {},
        "cost_centre": {},
    },
    branch_entities={BRANCH: ENTITY},
    employees={"emp-0001": BOSS},
    fields=FIELDS,
    probation_months=6,
    today=TODAY,
)


def check(*rows, taken_emails=(), taken_nids=()):
    checked = [
        rules.check_row(number, GOOD | row, COLUMNS, LOOKUPS)
        for number, row in enumerate(rows, start=2)
    ]
    rules.check_duplicates(checked, set(taken_emails), set(taken_nids), lambda nid: nid)
    rules.check_managers(checked, LOOKUPS.employees)
    return checked


def problems(row) -> set[str]:
    return {issue.column for issue in row.errors}


def test_a_good_row():
    (row,) = check(
        {
            "employee_code": "A-1",
            "nid": 1234567890,
            "phone": 1712345678,
            "date_of_birth": datetime(1990, 5, 1),  # noqa: DTZ001
            "blood_group": "o+",
            "manager": "emp-0001",
            "present_address.line": "House 1",
            "contact.name": "Karim",
            "contact.relation": "Brother",
            "contact.phone": "01812345678",
            "custom.height": "170.5",
            "custom.driver": "Yes",
            "custom.since": "31/12/2020",
        }
    )
    assert not row.errors, row.errors
    data = row.data
    assert (row.row, row.code) == (2, "A-1")
    assert data.nid == "1234567890"
    assert data.phone == "+8801712345678"
    assert data.date_of_birth == date(1990, 5, 1)
    assert data.blood_group == "O+"
    assert data.present_address.line == "House 1"
    assert data.contacts[0].name == "Karim"
    assert data.custom == {
        "shirt": "M",
        "height": 170.5,
        "driver": True,
        "since": "2020-12-31",
    }
    assert (data.job.branch_id, data.job.legal_entity_id) == (BRANCH, ENTITY)
    assert (data.job.employment_type, data.status) == ("part_time", "active")
    assert row.manager_id == BOSS


@pytest.mark.parametrize(
    ("changes", "column"),
    [
        ({"first_name": None}, "first_name"),
        ({"first_name": "  "}, "first_name"),
        ({"branch": None}, "branch"),
        ({"branch": "CTG"}, "branch"),
        ({"grade": "G1"}, "grade"),
        ({"join_date": "soon"}, "join_date"),
        ({"join_date": "2026-02-30"}, "join_date"),
        ({"join_date": None}, "join_date"),
        ({"status": "separated"}, "status"),
        ({"gender": "x"}, "gender"),
        ({"phone": "12"}, "phone"),
        ({"work_email": "nobody"}, "work_email"),
        ({"nid": "12"}, "nid"),
        # Excel keeps 15 digits only, so the rest of this one is lost already.
        ({"nid": 12345678901234567}, "nid"),
        ({"employee_code": "a b"}, "employee_code"),
        ({"employee_code": "EMP-0001"}, "employee_code"),
        ({"manager": "nobody"}, "manager"),
        ({"contact.name": "Karim"}, "contact.phone"),
        ({"custom.shirt": None}, "custom.shirt"),
        ({"custom.shirt": "XL"}, "custom.shirt"),
        ({"custom.height": "tall"}, "custom.height"),
        ({"custom.driver": "maybe"}, "custom.driver"),
        ({"custom.since": "x"}, "custom.since"),
    ],
)
def test_what_is_wrong_with_a_row(changes, column):
    (row,) = check(changes)
    assert column in problems(row)
    assert row.data is None


def test_messages_do_not_repeat_the_value():
    (row,) = check({"nid": "99-secret", "work_email": "secret", "branch": "secret"})
    assert len(row.errors) == 3
    assert not any("secret" in issue.message for issue in row.errors)


def test_duplicates_in_the_file_and_with_employees():
    rows = check(
        {"employee_code": "A1", "work_email": "a@b.co", "nid": "1234567890"},
        {"employee_code": "a1", "work_email": "A@b.co", "nid": "1234567890"},
        {"work_email": "used@b.co", "nid": "0987654321"},
        taken_emails={"used@b.co"},
        taken_nids={"0987654321"},
    )
    assert problems(rows[0]) == {"employee_code", "work_email", "nid"}
    assert problems(rows[1]) == {"employee_code", "work_email", "nid"}
    assert problems(rows[2]) == {"work_email", "nid"}


def test_managers_inside_the_file():
    rows = check(
        {"employee_code": "C", "manager": "b"},
        {"employee_code": "B", "manager": "A"},
        {"employee_code": "A"},
    )
    assert not any(row.errors for row in rows)
    assert [row.code for row in rules.managers_first(rows)] == ["A", "B", "C"]


def test_a_loop_of_managers():
    rows = check(
        {"employee_code": "A", "manager": "B"},
        {"employee_code": "B", "manager": "A"},
        {"employee_code": "C", "manager": "C"},
        {"employee_code": "D", "manager": "A"},
    )
    assert [problems(row) for row in rows] == [{"manager"}] * 4


def test_a_wrong_manager_stops_the_team():
    rows = check(
        {"employee_code": "A", "phone": "1"},
        {"employee_code": "B", "manager": "A"},
        {"employee_code": "C", "manager": "B"},
    )
    assert problems(rows[1]) == problems(rows[2]) == {"manager"}


@pytest.mark.parametrize(
    ("changes", "column"),
    [
        ({"status": "probation", "join_date": "2025-01-01"}, "join_date"),
        ({"employment_type": "contract"}, "contract_end_date"),
        (
            {"employment_type": "contract", "contract_end_date": "2026-05-01"},
            "contract_end_date",
        ),
    ],
)
def test_warnings_do_not_stop_a_row(changes, column):
    (row,) = check(changes)
    assert not row.errors
    assert [issue.column for issue in row.warnings] == [column]


def test_headings():
    found = rules.match_headings(["First name *", "BRANCH", None, "join_date"], COLUMNS)
    assert [c and c.key for c in found.columns] == [
        "first_name",
        "branch",
        None,
        "join_date",
    ]
    assert "Department" in found.missing
    # The file with errors comes back with this one.
    assert not rules.match_headings(["Errors"], COLUMNS).unknown
    wrong = rules.match_headings(["Salary", "Branch", "branch"], COLUMNS)
    assert wrong.unknown == ["Salary"]
    assert wrong.repeated == ["branch"]


def test_the_template_can_be_read_back():
    codes = {"branch": Codes([("DHK", "=Dhaka")]), "designation": Codes([("Boss", "")])}
    book = load_workbook(build_template(COLUMNS, codes))
    assert book.sheetnames == ["Employees", "Codes", "Read me"]
    sheet = book["Employees"]
    headings = [cell.value for cell in sheet[1]]
    assert "First name *" in headings
    assert "Shirt *" in headings
    assert sheet["A1"].comment
    assert not rules.match_headings(headings, COLUMNS).unknown
    assert sheet.data_validations.dataValidation
    assert {cell.data_type for row in book["Codes"] for cell in row} <= {"s", "n"}
    file = io.BytesIO()
    sheet.append(["X"])
    book.save(file)
    assert read_table(file.getvalue(), "Employees", 10)[1] == (2, ["X"])


def xlsx(rows) -> bytes:
    book = Workbook()
    for row in rows:
        book.active.append(row)
    file = io.BytesIO()
    book.save(file)
    return file.getvalue()


@pytest.mark.parametrize(
    "content",
    [
        xlsx([["a", "b"], [None, " "], ["x", None]]),
        "\ufeffa,b\n, \nx,\n".encode(),
        b"a;b\r\n;\r\nx;\r\n",
    ],
)
def test_empty_rows_are_skipped_and_numbers_kept(content):
    assert read_table(content, "Employees", 5) == [(1, ["a", "b"]), (3, ["x"])]


@pytest.mark.parametrize(
    "content", [b"", b"PK\x03\x04broken", b"\xff\xfe\x00a", b"a\x00b", b"%PDF-1.4"]
)
def test_files_that_are_no_table(content):
    with pytest.raises(InvalidSheetError):
        read_table(content, "Employees", 5)


def test_reading_stops_after_too_many_rows():
    assert len(read_table(b"a\n" + b"x\n" * 50, "Employees", 5)) == 6
