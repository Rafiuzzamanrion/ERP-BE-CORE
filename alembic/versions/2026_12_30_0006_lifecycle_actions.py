"""lifecycle actions

Revision: 0006
Follows: 0005
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

# In the order of creation.
TABLES = ("hrm_lifecycle_reminders", "hrm_lifecycle_actions")
REASONS = ("hire", "correction", "change")
ACTIONS = (
    "confirmation",
    "probation_extension",
    "promotion",
    "transfer",
    "grade_change",
    "employment_type_change",
    "contract_renewal",
)
SETTINGS = {
    "probation_months": (sa.Integer(), "6"),
    "probation_extension_months": (sa.Integer(), "3"),
    "confirmation_reminder_days": (postgresql.JSONB(), "[30, 7]"),
    "contract_reminder_days": (postgresql.JSONB(), "[60, 30, 7]"),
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


def _change_all_rows(table: str, statement: str) -> None:
    """Forced row level security hides every company's rows from the owner too."""
    op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
    op.execute(statement)
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")


def _allow_reasons(reasons: tuple[str, ...]) -> None:
    name = op.f("ck_employee_job_history_reason")
    allowed = ", ".join(f"'{reason}'" for reason in reasons)
    op.drop_constraint(name, "employee_job_history", type_="check")
    op.create_check_constraint(name, "employee_job_history", f"reason IN ({allowed})")


def upgrade() -> None:
    op.create_table(
        "hrm_lifecycle_reminders",
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "confirmation",
                "contract",
                name="kind",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("due_on", sa.Date(), nullable=False),
        sa.Column("reminder_day", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "employee_id"],
            ["employees.tenant_id", "employees.id"],
            name=op.f("fk_hrm_lifecycle_reminders_tenant_id_employee_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_hrm_lifecycle_reminders_tenant_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hrm_lifecycle_reminders")),
        sa.UniqueConstraint(
            "employee_id",
            "kind",
            "due_on",
            "reminder_day",
            name=op.f(
                "uq_hrm_lifecycle_reminders_employee_id_kind_due_on_reminder_day"
            ),
        ),
    )
    op.create_index(
        op.f("ix_hrm_lifecycle_reminders_tenant_id"),
        "hrm_lifecycle_reminders",
        ["tenant_id"],
        unique=False,
    )
    op.create_table(
        "hrm_lifecycle_actions",
        sa.Column("employee_id", sa.Uuid(), nullable=False),
        sa.Column(
            "type",
            sa.Enum(
                "confirmation",
                "probation_extension",
                "promotion",
                "transfer",
                "grade_change",
                "employment_type_change",
                "contract_renewal",
                name="type",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("changes", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("previous", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("reason", sa.String(length=255), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "draft",
                "pending_approval",
                "approved",
                "rejected",
                "cancelled",
                "applied",
                name="status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("approval_request_id", sa.Uuid(), nullable=True),
        sa.Column("applied_job_history_id", sa.Uuid(), nullable=True),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("problem", sa.String(length=60), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "document_id"],
            ["employee_documents.tenant_id", "employee_documents.id"],
            name=op.f("fk_hrm_lifecycle_actions_tenant_id_document_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "employee_id"],
            ["employees.tenant_id", "employees.id"],
            name=op.f("fk_hrm_lifecycle_actions_tenant_id_employee_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_hrm_lifecycle_actions_tenant_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hrm_lifecycle_actions")),
    )
    op.create_index(
        "ix_hrm_lifecycle_actions_due",
        "hrm_lifecycle_actions",
        ["status", "effective_from"],
        unique=False,
    )
    op.create_index(
        op.f("ix_hrm_lifecycle_actions_employee_id"),
        "hrm_lifecycle_actions",
        ["employee_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_hrm_lifecycle_actions_tenant_id"),
        "hrm_lifecycle_actions",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "uq_hrm_lifecycle_actions_open",
        "hrm_lifecycle_actions",
        ["employee_id", "type"],
        unique=True,
        postgresql_where="status IN ('draft', 'pending_approval', 'approved')",
    )
    op.add_column(
        "employees", sa.Column("probation_end_date", sa.Date(), nullable=True)
    )
    # Probation of six months, like the default of the new setting.
    _change_all_rows(
        "employees",
        "UPDATE employees SET probation_end_date = join_date + interval '6 months'"
        " WHERE status IN ('onboarding', 'probation')",
    )
    for column, (kind, default) in SETTINGS.items():
        op.add_column(
            "hrm_settings",
            sa.Column(column, kind, nullable=False, server_default=default),
        )
        # The app gives the value from now on.
        op.alter_column("hrm_settings", column, server_default=None)
    _allow_reasons(REASONS + ACTIONS)
    for table in TABLES:
        _isolate(table)
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON {table} TO erp_app")


def downgrade() -> None:
    names = ", ".join(f"'{action}'" for action in ACTIONS)
    _change_all_rows(
        "employee_job_history",
        "UPDATE employee_job_history SET reason = 'change'"  # noqa: S608
        f" WHERE reason IN ({names})",
    )
    _allow_reasons(REASONS)
    for column in SETTINGS:
        op.drop_column("hrm_settings", column)
    op.drop_column("employees", "probation_end_date")
    for table in reversed(TABLES):
        op.drop_table(table)
