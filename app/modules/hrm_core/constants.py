from enum import StrEnum

from app.core.permissions import PermissionDef, Scope

MODULE = "hrm"

ORG_READ = "hrm.org.read"
ORG_MANAGE = "hrm.org.manage"
EMPLOYEE_READ = "hrm.employee.read"
EMPLOYEE_CREATE = "hrm.employee.create"
EMPLOYEE_UPDATE = "hrm.employee.update"
SENSITIVE_READ = "hrm.employee.sensitive.read"
DOCUMENT_READ = "hrm.document.read"
DOCUMENT_MANAGE = "hrm.document.manage"
SETTINGS_MANAGE = "hrm.settings.manage"

PERMISSIONS = [
    PermissionDef(ORG_READ, "See branches, departments, job titles and the org chart"),
    PermissionDef(ORG_MANAGE, "Change branches, departments, job titles and grades"),
    PermissionDef(EMPLOYEE_READ, "See employees", tuple(Scope)),
    PermissionDef(EMPLOYEE_CREATE, "Add employees"),
    PermissionDef(EMPLOYEE_UPDATE, "Edit employees", (Scope.TEAM, Scope.ALL)),
    PermissionDef(SENSITIVE_READ, "See full NID, TIN and passport numbers"),
    PermissionDef(DOCUMENT_READ, "See employees' documents", tuple(Scope)),
    PermissionDef(DOCUMENT_MANAGE, "Add, replace and archive employees' documents"),
    PermissionDef(SETTINGS_MANAGE, "Change the settings of HRM"),
]

DEFAULT_CODE_PATTERN = "EMP-{seq:04}"
DEFAULT_REMINDER_DAYS = (30, 7, 0)
HEAD_OFFICE = ("Head office", "HO")

# Name, needs a number, needs an expiry date.
DOCUMENT_TYPES = [
    ("NID", True, False),
    ("Passport", True, True),
    ("Educational certificate", False, False),
    ("Experience certificate", False, False),
    ("Appointment letter", False, False),
    ("Contract", False, False),
    ("Photo ID card", False, True),
    ("Other", False, False),
]

EXPORT_LIMIT = 20_000


class OrgKind(StrEnum):
    """What an organisation is made of. The value is also the audit entity type."""

    LEGAL_ENTITY = "legal_entity"
    BRANCH = "branch"
    DEPARTMENT = "department"
    DESIGNATION = "designation"
    GRADE = "grade"
    COST_CENTRE = "cost_centre"


class Gender(StrEnum):
    FEMALE = "female"
    MALE = "male"
    OTHER = "other"
    UNDISCLOSED = "undisclosed"


class MaritalStatus(StrEnum):
    SINGLE = "single"
    MARRIED = "married"
    DIVORCED = "divorced"
    WIDOWED = "widowed"


class BloodGroup(StrEnum):
    A_POSITIVE = "A+"
    A_NEGATIVE = "A-"
    B_POSITIVE = "B+"
    B_NEGATIVE = "B-"
    AB_POSITIVE = "AB+"
    AB_NEGATIVE = "AB-"
    O_POSITIVE = "O+"
    O_NEGATIVE = "O-"


class FestivalGroup(StrEnum):
    """Which festival bonus somebody gets. Religion itself is not stored (ADR-035)."""

    EID = "eid"
    PUJA = "puja"
    CHRISTMAS = "christmas"
    BUDDHA_PURNIMA = "buddha_purnima"
    OTHER = "other"


class EmployeeStatus(StrEnum):
    ONBOARDING = "onboarding"
    PROBATION = "probation"
    ACTIVE = "active"
    # These two come with the lifecycle actions (HRM-EMP-04, HRM-EXIT-01).
    NOTICE = "notice"
    SEPARATED = "separated"


class EmploymentType(StrEnum):
    PERMANENT = "permanent"
    PROBATION = "probation"
    CONTRACT = "contract"
    INTERN = "intern"
    PART_TIME = "part_time"
    DAILY_WAGE = "daily_wage"


class JobReason(StrEnum):
    HIRE = "hire"
    CORRECTION = "correction"
    # Planned for a later day. HRM-EMP-04 adds promotion, transfer and the others.
    CHANGE = "change"


class CustomFieldType(StrEnum):
    TEXT = "text"
    NUMBER = "number"
    DATE = "date"
    SELECT = "select"
    BOOLEAN = "boolean"


class ExpiryState(StrEnum):
    NONE = "none"
    VALID = "valid"
    EXPIRING = "expiring"
    EXPIRED = "expired"


class LinkUse(StrEnum):
    VIEW = "view"
    DOWNLOAD = "download"
