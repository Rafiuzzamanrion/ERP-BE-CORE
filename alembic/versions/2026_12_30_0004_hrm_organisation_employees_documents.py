"""hrm organisation, employees and documents

Revision: 0004
Follows: 0003

Numbers that identify a person (nid, tin, passport, bin, document numbers) are encrypted
by the app, so the columns are plain text here (ADR-035).
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

_ALL = "SELECT, INSERT, UPDATE, DELETE"
_NO_DELETE = "SELECT, INSERT, UPDATE"
# In the order of creation.
GRANTS = {
    "cost_centres": _NO_DELETE,
    "employees": _ALL,
    "grades": _NO_DELETE,
    "hrm_custom_fields": _NO_DELETE,
    "hrm_document_types": _NO_DELETE,
    "hrm_settings": _NO_DELETE,
    "legal_entities": _NO_DELETE,
    "branches": _NO_DELETE,
    "departments": _NO_DELETE,
    "designations": _NO_DELETE,
    "employee_documents": _NO_DELETE,
    "employee_emergency_contacts": _ALL,
    "employee_document_reminders": _NO_DELETE,
    "employee_job_history": _ALL,
}


def _isolate(table: str) -> None:
    """The same as in 0001."""
    tenant = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY tenant_isolation ON {table}"
        f" USING (tenant_id = {tenant}) WITH CHECK (tenant_id = {tenant})"
    )


def upgrade() -> None:
    op.create_table(
        "cost_centres",
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("code", sa.String(length=20), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_cost_centres_tenant_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cost_centres")),
        sa.UniqueConstraint(
            "tenant_id", "code", name=op.f("uq_cost_centres_tenant_id_code")
        ),
        sa.UniqueConstraint(
            "tenant_id", "id", name=op.f("uq_cost_centres_tenant_id_id")
        ),
    )
    op.create_index(
        op.f("ix_cost_centres_tenant_id"), "cost_centres", ["tenant_id"], unique=False
    )
    op.create_table(
        "employees",
        sa.Column("employee_code", sa.String(length=40), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("first_name", sa.String(length=120), nullable=False),
        sa.Column("last_name", sa.String(length=120), nullable=False),
        sa.Column("name_bn", sa.String(length=240), nullable=True),
        sa.Column("photo_url", sa.String(length=500), nullable=True),
        sa.Column("photo_public_id", sa.String(length=255), nullable=True),
        sa.Column("work_email", sa.String(length=254), nullable=True),
        sa.Column("personal_email", sa.String(length=254), nullable=True),
        sa.Column("phone", sa.String(length=16), nullable=True),
        sa.Column("alternate_phone", sa.String(length=16), nullable=True),
        sa.Column("date_of_birth", sa.Date(), nullable=True),
        sa.Column(
            "gender",
            sa.Enum(
                "female",
                "male",
                "other",
                "undisclosed",
                name="gender",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=True,
        ),
        sa.Column(
            "marital_status",
            sa.Enum(
                "single",
                "married",
                "divorced",
                "widowed",
                name="marital_status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=True,
        ),
        sa.Column(
            "blood_group",
            sa.Enum(
                "A+",
                "A-",
                "B+",
                "B-",
                "AB+",
                "AB-",
                "O+",
                "O-",
                name="blood_group",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=True,
        ),
        sa.Column(
            "festival_group",
            sa.Enum(
                "eid",
                "puja",
                "christmas",
                "buddha_purnima",
                "other",
                name="festival_group",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=True,
        ),
        sa.Column("nid", sa.Text(), nullable=True),
        sa.Column("nid_index", sa.String(length=64), nullable=True),
        sa.Column("tin", sa.Text(), nullable=True),
        sa.Column("passport_number", sa.Text(), nullable=True),
        sa.Column("passport_index", sa.String(length=64), nullable=True),
        sa.Column(
            "present_address", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column(
            "permanent_address", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column("join_date", sa.Date(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "onboarding",
                "probation",
                "active",
                "notice",
                "separated",
                name="status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("contract_end_date", sa.Date(), nullable=True),
        sa.Column("custom", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_employees_tenant_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_employees_user_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_employees")),
        sa.UniqueConstraint(
            "tenant_id",
            "employee_code",
            name=op.f("uq_employees_tenant_id_employee_code"),
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_employees_tenant_id_id")),
        sa.UniqueConstraint(
            "tenant_id", "user_id", name=op.f("uq_employees_tenant_id_user_id")
        ),
    )
    op.create_index(
        "ix_employees_nid_index", "employees", ["tenant_id", "nid_index"], unique=False
    )
    op.create_index(
        "ix_employees_passport_index",
        "employees",
        ["tenant_id", "passport_index"],
        unique=False,
    )
    op.create_index(
        op.f("ix_employees_tenant_id"), "employees", ["tenant_id"], unique=False
    )
    op.create_table(
        "grades",
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("code", sa.String(length=20), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False),
        sa.Column("salary_min", sa.BigInteger(), nullable=True),
        sa.Column("salary_max", sa.BigInteger(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_grades_tenant_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_grades")),
        sa.UniqueConstraint("tenant_id", "code", name=op.f("uq_grades_tenant_id_code")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_grades_tenant_id_id")),
    )
    op.create_index(op.f("ix_grades_tenant_id"), "grades", ["tenant_id"], unique=False)
    op.create_table(
        "hrm_custom_fields",
        sa.Column("entity", sa.String(length=40), nullable=False),
        sa.Column("key", sa.String(length=60), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=False),
        sa.Column(
            "type",
            sa.Enum(
                "text",
                "number",
                "date",
                "select",
                "boolean",
                name="type",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("options", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("required", sa.Boolean(), nullable=False),
        sa.Column("section", sa.String(length=120), nullable=False),
        sa.Column("sort", sa.Integer(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_hrm_custom_fields_tenant_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hrm_custom_fields")),
        sa.UniqueConstraint(
            "tenant_id",
            "entity",
            "key",
            name=op.f("uq_hrm_custom_fields_tenant_id_entity_key"),
        ),
    )
    op.create_index(
        op.f("ix_hrm_custom_fields_tenant_id"),
        "hrm_custom_fields",
        ["tenant_id"],
        unique=False,
    )
    op.create_table(
        "hrm_document_types",
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("requires_number", sa.Boolean(), nullable=False),
        sa.Column("requires_expiry", sa.Boolean(), nullable=False),
        sa.Column(
            "reminder_days", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_hrm_document_types_tenant_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hrm_document_types")),
        sa.UniqueConstraint(
            "tenant_id", "id", name=op.f("uq_hrm_document_types_tenant_id_id")
        ),
        sa.UniqueConstraint(
            "tenant_id", "name", name=op.f("uq_hrm_document_types_tenant_id_name")
        ),
    )
    op.create_index(
        op.f("ix_hrm_document_types_tenant_id"),
        "hrm_document_types",
        ["tenant_id"],
        unique=False,
    )
    op.create_table(
        "hrm_settings",
        sa.Column("employee_code_pattern", sa.String(length=32), nullable=False),
        sa.Column("next_employee_number", sa.Integer(), nullable=False),
        sa.Column("email_document_reminders", sa.Boolean(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_hrm_settings_tenant_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hrm_settings")),
        sa.UniqueConstraint("tenant_id", name=op.f("uq_hrm_settings_tenant_id")),
    )
    op.create_index(
        op.f("ix_hrm_settings_tenant_id"), "hrm_settings", ["tenant_id"], unique=False
    )
    op.create_table(
        "legal_entities",
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("short_name", sa.String(length=40), nullable=True),
        sa.Column("tin", sa.Text(), nullable=True),
        sa.Column("bin", sa.Text(), nullable=True),
        sa.Column("address", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("logo_url", sa.String(length=500), nullable=True),
        sa.Column("logo_public_id", sa.String(length=255), nullable=True),
        sa.Column("is_default", sa.Boolean(), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_legal_entities_tenant_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_legal_entities")),
        sa.UniqueConstraint(
            "tenant_id", "id", name=op.f("uq_legal_entities_tenant_id_id")
        ),
        sa.UniqueConstraint(
            "tenant_id", "name", name=op.f("uq_legal_entities_tenant_id_name")
        ),
    )
    op.create_index(
        op.f("ix_legal_entities_tenant_id"),
        "legal_entities",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "uq_legal_entities_default",
        "legal_entities",
        ["tenant_id"],
        unique=True,
        postgresql_where="is_default",
    )
    op.create_table(
        "branches",
        sa.Column("legal_entity_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("code", sa.String(length=20), nullable=False),
        sa.Column("address", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("phone", sa.String(length=16), nullable=True),
        sa.Column("timezone", sa.String(length=64), nullable=False),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "legal_entity_id"],
            ["legal_entities.tenant_id", "legal_entities.id"],
            name=op.f("fk_branches_tenant_id_legal_entity_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_branches_tenant_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_branches")),
        sa.UniqueConstraint(
            "tenant_id", "code", name=op.f("uq_branches_tenant_id_code")
        ),
        sa.UniqueConstraint("tenant_id", "id", name=op.f("uq_branches_tenant_id_id")),
    )
    op.create_index(
        op.f("ix_branches_legal_entity_id"),
        "branches",
        ["legal_entity_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_branches_tenant_id"), "branches", ["tenant_id"], unique=False
    )
    op.create_table(
        "departments",
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("code", sa.String(length=20), nullable=False),
        sa.Column("parent_id", sa.Uuid(), nullable=True),
        sa.Column("head_employee_id", sa.Uuid(), nullable=True),
        sa.Column("cost_centre_id", sa.Uuid(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "cost_centre_id"],
            ["cost_centres.tenant_id", "cost_centres.id"],
            name=op.f("fk_departments_tenant_id_cost_centre_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "head_employee_id"],
            ["employees.tenant_id", "employees.id"],
            name=op.f("fk_departments_tenant_id_head_employee_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "parent_id"],
            ["departments.tenant_id", "departments.id"],
            name=op.f("fk_departments_tenant_id_parent_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_departments_tenant_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_departments")),
        sa.UniqueConstraint(
            "tenant_id", "code", name=op.f("uq_departments_tenant_id_code")
        ),
        sa.UniqueConstraint(
            "tenant_id", "id", name=op.f("uq_departments_tenant_id_id")
        ),
    )
    op.create_index(
        op.f("ix_departments_parent_id"), "departments", ["parent_id"], unique=False
    )
    op.create_index(
        op.f("ix_departments_tenant_id"), "departments", ["tenant_id"], unique=False
    )
    op.create_table(
        "designations",
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("grade_id", sa.Uuid(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "grade_id"],
            ["grades.tenant_id", "grades.id"],
            name=op.f("fk_designations_tenant_id_grade_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_designations_tenant_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_designations")),
        sa.UniqueConstraint(
            "tenant_id", "id", name=op.f("uq_designations_tenant_id_id")
        ),
        sa.UniqueConstraint(
            "tenant_id", "title", name=op.f("uq_designations_tenant_id_title")
        ),
    )
    op.create_index(
        op.f("ix_designations_tenant_id"), "designations", ["tenant_id"], unique=False
    )
    op.create_table(
        "employee_documents",
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("document_type_id", sa.Uuid(), nullable=False),
        sa.Column("series_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("replaced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("number", sa.Text(), nullable=True),
        sa.Column("issued_on", sa.Date(), nullable=True),
        sa.Column("expires_on", sa.Date(), nullable=True),
        sa.Column("storage_key", sa.String(length=255), nullable=False),
        sa.Column("file_name", sa.String(length=120), nullable=False),
        sa.Column("content_type", sa.String(length=100), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("uploaded_by", sa.Uuid(), nullable=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "document_type_id"],
            ["hrm_document_types.tenant_id", "hrm_document_types.id"],
            name=op.f("fk_employee_documents_tenant_id_document_type_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "employee_id"],
            ["employees.tenant_id", "employees.id"],
            name=op.f("fk_employee_documents_tenant_id_employee_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_employee_documents_tenant_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_employee_documents")),
        sa.UniqueConstraint(
            "series_id", "version", name=op.f("uq_employee_documents_series_id_version")
        ),
        sa.UniqueConstraint(
            "storage_key", name=op.f("uq_employee_documents_storage_key")
        ),
        sa.UniqueConstraint(
            "tenant_id", "id", name=op.f("uq_employee_documents_tenant_id_id")
        ),
    )
    op.create_index(
        op.f("ix_employee_documents_employee_id"),
        "employee_documents",
        ["employee_id"],
        unique=False,
    )
    op.create_index(
        "ix_employee_documents_expiry",
        "employee_documents",
        ["tenant_id", "expires_on"],
        unique=False,
    )
    op.create_index(
        op.f("ix_employee_documents_tenant_id"),
        "employee_documents",
        ["tenant_id"],
        unique=False,
    )
    op.create_table(
        "employee_emergency_contacts",
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("relation", sa.String(length=60), nullable=False),
        sa.Column("phone", sa.String(length=16), nullable=False),
        sa.Column("address", sa.String(length=500), nullable=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "employee_id"],
            ["employees.tenant_id", "employees.id"],
            name=op.f("fk_employee_emergency_contacts_tenant_id_employee_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_employee_emergency_contacts_tenant_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_employee_emergency_contacts")),
    )
    op.create_index(
        op.f("ix_employee_emergency_contacts_employee_id"),
        "employee_emergency_contacts",
        ["employee_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_employee_emergency_contacts_tenant_id"),
        "employee_emergency_contacts",
        ["tenant_id"],
        unique=False,
    )
    op.create_table(
        "employee_document_reminders",
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("reminder_day", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "document_id"],
            ["employee_documents.tenant_id", "employee_documents.id"],
            name=op.f("fk_employee_document_reminders_tenant_id_document_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_employee_document_reminders_tenant_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_employee_document_reminders")),
        sa.UniqueConstraint(
            "document_id",
            "reminder_day",
            name=op.f("uq_employee_document_reminders_document_id_reminder_day"),
        ),
    )
    op.create_index(
        op.f("ix_employee_document_reminders_tenant_id"),
        "employee_document_reminders",
        ["tenant_id"],
        unique=False,
    )
    op.create_table(
        "employee_job_history",
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("legal_entity_id", sa.Uuid(), nullable=False),
        sa.Column("branch_id", sa.Uuid(), nullable=False),
        sa.Column("department_id", sa.Uuid(), nullable=False),
        sa.Column("designation_id", sa.Uuid(), nullable=False),
        sa.Column("grade_id", sa.Uuid(), nullable=True),
        sa.Column("cost_centre_id", sa.Uuid(), nullable=True),
        sa.Column("manager_employee_id", sa.Uuid(), nullable=True),
        sa.Column(
            "employment_type",
            sa.Enum(
                "permanent",
                "probation",
                "contract",
                "intern",
                "part_time",
                "daily_wage",
                name="employment_type",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column(
            "reason",
            sa.Enum(
                "hire",
                "correction",
                "change",
                name="reason",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("note", sa.String(length=500), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "effective_to >= effective_from", name=op.f("ck_employee_job_history_dates")
        ),
        sa.CheckConstraint(
            "manager_employee_id <> employee_id",
            name=op.f("ck_employee_job_history_manager"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "branch_id"],
            ["branches.tenant_id", "branches.id"],
            name=op.f("fk_employee_job_history_tenant_id_branch_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "cost_centre_id"],
            ["cost_centres.tenant_id", "cost_centres.id"],
            name=op.f("fk_employee_job_history_tenant_id_cost_centre_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "department_id"],
            ["departments.tenant_id", "departments.id"],
            name=op.f("fk_employee_job_history_tenant_id_department_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "designation_id"],
            ["designations.tenant_id", "designations.id"],
            name=op.f("fk_employee_job_history_tenant_id_designation_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "employee_id"],
            ["employees.tenant_id", "employees.id"],
            name=op.f("fk_employee_job_history_tenant_id_employee_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "grade_id"],
            ["grades.tenant_id", "grades.id"],
            name=op.f("fk_employee_job_history_tenant_id_grade_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "legal_entity_id"],
            ["legal_entities.tenant_id", "legal_entities.id"],
            name=op.f("fk_employee_job_history_tenant_id_legal_entity_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "manager_employee_id"],
            ["employees.tenant_id", "employees.id"],
            name=op.f("fk_employee_job_history_tenant_id_manager_employee_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_employee_job_history_tenant_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_employee_job_history")),
        sa.UniqueConstraint(
            "employee_id",
            "effective_from",
            name=op.f("uq_employee_job_history_employee_id_effective_from"),
        ),
    )
    op.create_index(
        op.f("ix_employee_job_history_branch_id"),
        "employee_job_history",
        ["branch_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_employee_job_history_department_id"),
        "employee_job_history",
        ["department_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_employee_job_history_designation_id"),
        "employee_job_history",
        ["designation_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_employee_job_history_manager_employee_id"),
        "employee_job_history",
        ["manager_employee_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_employee_job_history_tenant_id"),
        "employee_job_history",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "uq_employee_job_history_open",
        "employee_job_history",
        ["employee_id"],
        unique=True,
        postgresql_where="effective_to IS NULL",
    )
    for table, rights in GRANTS.items():
        _isolate(table)
        op.execute(f"GRANT {rights} ON {table} TO erp_app")


def downgrade() -> None:
    for table in reversed(GRANTS):
        op.drop_table(table)
