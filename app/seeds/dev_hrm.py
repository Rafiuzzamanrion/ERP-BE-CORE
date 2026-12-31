"""A sample company for local development only. Nobody and no number in it is real."""

from datetime import date, timedelta
from io import BytesIO
from uuid import UUID

from fastapi import UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import RequestContext, set_context
from app.core.database import transaction
from app.core.tenancy import set_tenant
from app.core.timezone import today
from app.integrations.storage import b2
from app.modules.hrm_core.constants import (
    HEAD_OFFICE,
    MODULE,
    EmployeeStatus,
    EmploymentType,
    OrgKind,
)
from app.modules.hrm_core.repositories.employee_repository import EmployeeRepository
from app.modules.hrm_core.schemas.document_schema import DocumentInput
from app.modules.hrm_core.schemas.employee_schema import (
    ContactInput,
    EmployeeCreate,
    JobChange,
    JobInput,
)
from app.modules.hrm_core.schemas.organization_schema import (
    BranchInput,
    CostCentreInput,
    DepartmentInput,
    DesignationInput,
    GradeInput,
    OrgQuery,
)
from app.modules.hrm_core.services.document_service import DocumentService
from app.modules.hrm_core.services.employee_service import EmployeeService
from app.modules.hrm_core.services.job_service import JobService
from app.modules.hrm_core.services.organization_service import OrganizationService
from app.modules.hrm_core.services.settings_service import HrmSettingsService
from app.modules.tenants.services.tenant_service import TenantService
from app.seeds.dev_accounts import (
    DEV_COMPANY,
    SECOND_COMPANY,
    account_of,
    company_of,
)

CHATTOGRAM = "CTG"
GRADES = [  # Name, code, rank, lowest and highest monthly salary in taka.
    ("Executive", "G1", 1, 250_000, 600_000),
    ("Senior management", "G2", 2, 150_000, 300_000),
    ("Management", "G3", 3, 80_000, 180_000),
    ("Officer", "G4", 4, 35_000, 90_000),
    ("Support staff", "G5", 5, 15_000, 35_000),
]
COST_CENTRES = [("Operations", "CC-OPS"), ("Administration", "CC-ADM")]
DEPARTMENTS = [  # Name, code, the one above it, cost centre.
    ("Management", "MGT", None, "CC-ADM"),
    ("Human resources", "HR", "MGT", "CC-ADM"),
    ("Finance", "FIN", "MGT", "CC-ADM"),
    ("Engineering", "ENG", "MGT", "CC-OPS"),
    ("Quality assurance", "QA", "ENG", "CC-OPS"),
    ("Sales", "SAL", "MGT", "CC-OPS"),
]
DESIGNATIONS = {  # The grade of each.
    "Managing director": "G1",
    "Head of department": "G2",
    "HR manager": "G3",
    "HR officer": "G4",
    "Accountant": "G4",
    "Team lead": "G3",
    "Software engineer": "G4",
    "QA engineer": "G4",
    "Sales executive": "G4",
    "Office assistant": "G5",
}
# First and last name, designation, department, manager, days since the first day.
# Dhaka, permanent and active, unless the lists below say otherwise. The probation of
# Yasmin and the contract of Zahid end soon, so that "Due soon" has something to show.
PEOPLE = [
    ("Dev", "Owner", "Managing director", "MGT", None, 2900),
    ("Harun", "Sample", "HR manager", "HR", "Dev Owner", 2100),
    ("Olive", "Sample", "HR officer", "HR", "Harun Sample", 900),
    ("Farida", "Sample", "Head of department", "FIN", "Dev Owner", 2400),
    ("Arif", "Sample", "Accountant", "FIN", "Farida Sample", 1300),
    ("Bithi", "Sample", "Accountant", "FIN", "Farida Sample", 420),
    ("Kamal", "Sample", "Head of department", "ENG", "Dev Owner", 2600),
    ("Tania", "Sample", "Team lead", "ENG", "Kamal Sample", 1800),
    ("Dev", "Employee", "Software engineer", "ENG", "Tania Sample", 700),
    ("Imran", "Sample", "Software engineer", "ENG", "Tania Sample", 640),
    ("Jui", "Sample", "Software engineer", "ENG", "Tania Sample", 380),
    ("Liton", "Sample", "Software engineer", "ENG", "Tania Sample", 60),
    ("Mitu", "Sample", "Software engineer", "ENG", "Tania Sample", 45),
    ("Nadia", "Sample", "Team lead", "QA", "Kamal Sample", 1500),
    ("Omar", "Sample", "QA engineer", "QA", "Nadia Sample", 800),
    ("Parvin", "Sample", "QA engineer", "QA", "Nadia Sample", 260),
    ("Rony", "Sample", "QA engineer", "QA", "Nadia Sample", 30),
    ("Salma", "Sample", "Head of department", "SAL", "Dev Owner", 2000),
    ("Tuhin", "Sample", "Team lead", "SAL", "Salma Sample", 1100),
    ("Uzzal", "Sample", "Sales executive", "SAL", "Tuhin Sample", 500),
    ("Wahida", "Sample", "Sales executive", "SAL", "Tuhin Sample", 340),
    ("Yasmin", "Sample", "Sales executive", "SAL", "Tuhin Sample", 160),
    ("Zahid", "Sample", "Sales executive", "SAL", "Salma Sample", 150),
    ("Babul", "Sample", "Office assistant", "MGT", "Harun Sample", 1700),
    ("Chameli", "Sample", "Office assistant", "MGT", "Harun Sample", -14),
]
IN_CHATTOGRAM = {"Tuhin", "Uzzal", "Wahida", "Yasmin", "Babul"}
ON_PROBATION = {"Liton", "Mitu", "Rony", "Yasmin"}
OTHER_TYPES = {
    "Zahid": EmploymentType.CONTRACT,
    "Babul": EmploymentType.PART_TIME,
    "Rony": EmploymentType.INTERN,
}
ACCOUNTS = {
    "Dev Owner": "owner@dev.example.com",
    "Dev Employee": "employee@dev.example.com",
    "Harun Sample": "hr@dev.example.com",
    "Olive Sample": "officer@dev.example.com",
}
DOCUMENTS = [  # Whose, type, title, number, days until it expires.
    ("Dev Employee", "NID", "National ID", "9990000009", None),
    ("Dev Employee", "Passport", "Passport", "TEST00009", 400),
    ("Imran Sample", "Passport", "Passport", "TEST00010", -12),
    ("Jui Sample", "Photo ID card", "Office ID card", None, 5),
    ("Tania Sample", "Passport", "Passport", "TEST00008", 25),
    ("Zahid Sample", "Contract", "Contract", None, 45),
]


def sample_pdf(title: str) -> bytes:
    """The smallest PDF that a browser shows, with one line of text."""
    text = f"BT /F1 24 Tf 72 720 Td ({title} - SAMPLE, NOT REAL) Tj ET".encode()
    parts = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R"
        b" /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(text), text),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    content, offsets = b"%PDF-1.4\n", []
    for number, part in enumerate(parts, 1):
        offsets.append(len(content))
        content += b"%d 0 obj\n%s\nendobj\n" % (number, part)
    table = b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    size = len(parts) + 1
    return content + (
        b"xref\n0 %d\n0000000000 65535 f \n%strailer\n<< /Size %d /Root 1 0 R >>\n"
        b"startxref\n%d\n%%%%EOF\n" % (size, table, size, len(content))
    )


async def seed_dev_hrm(session: AsyncSession) -> None:
    """Fill the first company once, and keep HRM switched off in the second one."""
    tenants = TenantService(session)
    first = await company_of(session, DEV_COMPANY)
    second = await company_of(session, SECOND_COMPANY)
    owner = await account_of(session, ACCOUNTS["Dev Owner"])
    set_context(RequestContext(request_id="dev-seed", actor_id=owner))

    await set_tenant(session, second)
    if MODULE in await tenants.active_modules(second):
        await tenants.revoke_module(second, MODULE)

    await set_tenant(session, first)
    detail = await tenants.get_detail(first)
    if not any(
        m.module_code == MODULE and m.valid_until is None for m in detail.modules
    ):
        # The trial ends after two weeks, the sample company should not.
        await tenants.grant_module(first, MODULE, None)
    if not await EmployeeRepository(session).all():
        await b2.create_bucket()
        async with transaction(session):
            await _fill(session)
    await set_tenant(session, None)


async def _fill(session: AsyncSession) -> None:
    day = today()
    refs = await _organization(session)
    people = await _people(session, refs, day)
    await _job_changes(session, refs, people, day)
    await _documents(session, people, day)


async def _organization(session: AsyncSession) -> dict[str, UUID]:
    """The ids by code, and those of designations by name."""
    service = OrganizationService(session)
    entity = (await service.list_page(OrgKind.LEGAL_ENTITY, OrgQuery()))[0][0]
    refs = {"entity": entity.id}
    branches = {
        b.code: b for b in (await service.list_page(OrgKind.BRANCH, OrgQuery()))[0]
    }

    head_office = branches[HEAD_OFFICE[1]]
    await service.update(
        OrgKind.BRANCH,
        head_office.id,
        BranchInput(
            name="Dhaka head office",
            code=head_office.code,
            legal_entity_id=entity.id,
            address={"area": "Sample area", "district": "Dhaka"},
        ),
    )
    refs[HEAD_OFFICE[1]] = head_office.id

    async def add(kind: OrgKind, key: str, data) -> None:
        refs[key] = (await service.create(kind, data)).id

    await add(
        OrgKind.BRANCH,
        CHATTOGRAM,
        BranchInput(
            name="Chattogram",
            code=CHATTOGRAM,
            legal_entity_id=entity.id,
            address={"area": "Sample area", "district": "Chattogram"},
        ),
    )
    for name, code, rank, lowest, highest in GRADES:
        grade = GradeInput(
            name=name,
            code=code,
            rank=rank,
            salary_min=lowest * 100,
            salary_max=highest * 100,
        )
        await add(OrgKind.GRADE, code, grade)
    for name, code in COST_CENTRES:
        await add(OrgKind.COST_CENTRE, code, CostCentreInput(name=name, code=code))
    for name, code, parent, cost_centre in DEPARTMENTS:
        department = DepartmentInput(
            name=name,
            code=code,
            parent_id=refs[parent] if parent else None,
            cost_centre_id=refs[cost_centre],
        )
        await add(OrgKind.DEPARTMENT, code, department)
    for name, grade in DESIGNATIONS.items():
        await add(
            OrgKind.DESIGNATION,
            name,
            DesignationInput(name=name, grade_id=refs[grade]),
        )
    return refs


async def _people(
    session: AsyncSession, refs: dict[str, UUID], day: date
) -> dict[str, UUID]:
    service = EmployeeService(session)
    cost_centres = {code: centre for _, code, _, centre in DEPARTMENTS}
    people: dict[str, UUID] = {}
    for number, person in enumerate(PEOPLE, 1):
        first_name, last_name, designation, department, manager, days = person
        name = f"{first_name} {last_name}"
        account = ACCOUNTS.get(name)
        if days < 0:
            status = EmployeeStatus.ONBOARDING
        elif first_name in ON_PROBATION:
            status = EmployeeStatus.PROBATION
        else:
            status = EmployeeStatus.ACTIVE
        employee = await service.create(
            EmployeeCreate(
                first_name=first_name,
                last_name=last_name,
                user_id=await account_of(session, account) if account else None,
                work_email=account or f"{first_name.lower()}.sample@example.com",
                phone=f"+88017000001{number:02}",
                date_of_birth=date(1975 + number, number % 12 + 1, number),
                nid=f"99900000{number:02}",
                tin=f"9990000000{number:02}",
                join_date=day - timedelta(days=days),
                status=status,
                contract_end_date=day + timedelta(days=45)
                if OTHER_TYPES.get(first_name) is EmploymentType.CONTRACT
                else None,
                job=JobInput(
                    legal_entity_id=refs["entity"],
                    branch_id=refs[
                        CHATTOGRAM if first_name in IN_CHATTOGRAM else HEAD_OFFICE[1]
                    ],
                    department_id=refs[department],
                    designation_id=refs[designation],
                    grade_id=refs[DESIGNATIONS[designation]],
                    cost_centre_id=refs[cost_centres[department]],
                    manager_employee_id=people[manager] if manager else None,
                    employment_type=OTHER_TYPES.get(
                        first_name, EmploymentType.PERMANENT
                    ),
                ),
                contacts=[
                    ContactInput(
                        name=f"Contact of {name}",
                        relation="Sibling",
                        phone=f"+88018000001{number:02}",
                    )
                ],
            )
        )
        people[name] = employee.id
    return people


async def _job_changes(
    session: AsyncSession, refs: dict[str, UUID], people: dict[str, UUID], day: date
) -> None:
    """A timeline with a past, a present and a planned part."""
    service = JobService(session)
    job = {
        "legal_entity_id": refs["entity"],
        "branch_id": refs[HEAD_OFFICE[1]],
        "designation_id": refs["Software engineer"],
        "grade_id": refs["G4"],
        "cost_centre_id": refs["CC-OPS"],
        "employment_type": EmploymentType.PERMANENT,
    }
    for days, department, manager, note in (
        (-300, "QA", "Nadia Sample", "Helps the test team"),
        (-120, "ENG", "Tania Sample", "Back in the product team"),
        (45, "QA", "Nadia Sample", "Planned move"),
    ):
        change = JobChange(
            **job,
            department_id=refs[department],
            manager_employee_id=people[manager],
            effective_from=day + timedelta(days=days),
            note=note,
        )
        await service.change(people["Dev Employee"], change)


async def _documents(session: AsyncSession, people: dict[str, UUID], day: date) -> None:
    service = DocumentService(session)
    employees = EmployeeRepository(session)
    types = {t.name: t.id for t in await HrmSettingsService(session).list_types()}
    for name, kind, title, number, days in DOCUMENTS:
        await service.create(
            await employees.get(people[name]),
            DocumentInput(
                document_type_id=types[kind],
                title=title,
                number=number,
                issued_on=day - timedelta(days=500),
                expires_on=None if days is None else day + timedelta(days=days),
            ),
            UploadFile(BytesIO(sample_pdf(title)), filename=f"{title}.pdf"),
        )
