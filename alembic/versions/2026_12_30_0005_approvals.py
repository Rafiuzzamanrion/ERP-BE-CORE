"""approvals

Revision: 0005
Follows: 0004
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

_ALL = "SELECT, INSERT, UPDATE, DELETE"
_NO_DELETE = "SELECT, INSERT, UPDATE"
# In the order of creation.
GRANTS = {
    "approval_delegations": _ALL,
    "approval_settings": _NO_DELETE,
    "approval_workflows": _NO_DELETE,
    "approval_requests": _NO_DELETE,
    "approval_workflow_steps": _ALL,
    "approval_tasks": _NO_DELETE,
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
        "approval_delegations",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("delegate_user_id", sa.Uuid(), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ends_on", sa.Date(), nullable=False),
        sa.Column(
            "subject_types", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column("reason", sa.String(length=255), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "delegate_user_id <> user_id", name=op.f("ck_approval_delegations_delegate")
        ),
        sa.CheckConstraint(
            "ends_on >= starts_on", name=op.f("ck_approval_delegations_dates")
        ),
        sa.ForeignKeyConstraint(
            ["delegate_user_id"],
            ["users.id"],
            name=op.f("fk_approval_delegations_delegate_user_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_approval_delegations_tenant_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_approval_delegations_user_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approval_delegations")),
    )
    op.create_index(
        op.f("ix_approval_delegations_delegate_user_id"),
        "approval_delegations",
        ["delegate_user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_approval_delegations_tenant_id"),
        "approval_delegations",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_approval_delegations_user_id"),
        "approval_delegations",
        ["user_id"],
        unique=False,
    )
    op.create_table(
        "approval_settings",
        sa.Column("reminder_hours", sa.Integer(), nullable=False),
        sa.Column("escalation_hours", sa.Integer(), nullable=False),
        sa.Column("email_notifications", sa.Boolean(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_approval_settings_tenant_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approval_settings")),
        sa.UniqueConstraint("tenant_id", name=op.f("uq_approval_settings_tenant_id")),
    )
    op.create_index(
        op.f("ix_approval_settings_tenant_id"),
        "approval_settings",
        ["tenant_id"],
        unique=False,
    )
    op.create_table(
        "approval_workflows",
        sa.Column("subject_type", sa.String(length=80), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column(
            "conditions", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column("is_default", sa.Boolean(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "active OR NOT is_default",
            name=op.f("ck_approval_workflows_default_is_active"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_approval_workflows_tenant_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approval_workflows")),
        sa.UniqueConstraint(
            "tenant_id", "id", name=op.f("uq_approval_workflows_tenant_id_id")
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "subject_type",
            "name",
            name=op.f("uq_approval_workflows_tenant_id_subject_type_name"),
        ),
    )
    op.create_index(
        op.f("ix_approval_workflows_tenant_id"),
        "approval_workflows",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "uq_approval_workflows_default",
        "approval_workflows",
        ["tenant_id", "subject_type"],
        unique=True,
        postgresql_where="is_default",
    )
    op.create_table(
        "approval_requests",
        sa.Column("subject_type", sa.String(length=80), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("summary", sa.String(length=255), nullable=False),
        sa.Column("context", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("about_user_id", sa.Uuid(), nullable=True),
        sa.Column("workflow_id", sa.Uuid(), nullable=False),
        sa.Column("steps", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "approved",
                "rejected",
                "withdrawn",
                "cancelled",
                name="status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("current_position", sa.Integer(), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["about_user_id"],
            ["users.id"],
            name=op.f("fk_approval_requests_about_user_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["users.id"],
            name=op.f("fk_approval_requests_requested_by"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "workflow_id"],
            ["approval_workflows.tenant_id", "approval_workflows.id"],
            name=op.f("fk_approval_requests_tenant_id_workflow_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_approval_requests_tenant_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approval_requests")),
        sa.UniqueConstraint(
            "tenant_id", "id", name=op.f("uq_approval_requests_tenant_id_id")
        ),
    )
    op.create_index(
        op.f("ix_approval_requests_requested_by"),
        "approval_requests",
        ["requested_by"],
        unique=False,
    )
    op.create_index(
        op.f("ix_approval_requests_subject_id"),
        "approval_requests",
        ["subject_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_approval_requests_tenant_id"),
        "approval_requests",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "uq_approval_requests_pending",
        "approval_requests",
        ["tenant_id", "subject_type", "subject_id"],
        unique=True,
        postgresql_where="status = 'pending'",
    )
    op.create_table(
        "approval_workflow_steps",
        sa.Column("workflow_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column(
            "approver_kind",
            sa.Enum(
                "line_manager",
                "department_head",
                "role",
                "user",
                name="approver_kind",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("line_level", sa.Integer(), nullable=True),
        sa.Column("approver_ref", sa.Uuid(), nullable=True),
        sa.Column(
            "mode",
            sa.Enum(
                "any_one",
                "all",
                name="mode",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("escalate_after_hours", sa.Integer(), nullable=True),
        sa.Column(
            "escalate_to",
            sa.Enum(
                "role",
                "user",
                name="escalate_to",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=True,
        ),
        sa.Column("escalate_to_ref", sa.Uuid(), nullable=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id", "workflow_id"],
            ["approval_workflows.tenant_id", "approval_workflows.id"],
            name=op.f("fk_approval_workflow_steps_tenant_id_workflow_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_approval_workflow_steps_tenant_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approval_workflow_steps")),
        sa.UniqueConstraint(
            "workflow_id",
            "position",
            name=op.f("uq_approval_workflow_steps_workflow_id_position"),
        ),
    )
    op.create_index(
        op.f("ix_approval_workflow_steps_tenant_id"),
        "approval_workflow_steps",
        ["tenant_id"],
        unique=False,
    )
    op.create_table(
        "approval_tasks",
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("approver_user_id", sa.Uuid(), nullable=False),
        sa.Column("on_behalf_of_user_id", sa.Uuid(), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "open",
                "approved",
                "rejected",
                "skipped",
                "expired",
                name="status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=False,
        ),
        sa.Column("comment", sa.String(length=500), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reminded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("escalated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["approver_user_id"],
            ["users.id"],
            name=op.f("fk_approval_tasks_approver_user_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["on_behalf_of_user_id"],
            ["users.id"],
            name=op.f("fk_approval_tasks_on_behalf_of_user_id"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "request_id"],
            ["approval_requests.tenant_id", "approval_requests.id"],
            name=op.f("fk_approval_tasks_tenant_id_request_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_approval_tasks_tenant_id"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approval_tasks")),
    )
    op.create_index(
        "ix_approval_tasks_open",
        "approval_tasks",
        ["approver_user_id"],
        unique=False,
        postgresql_where="status = 'open'",
    )
    op.create_index(
        op.f("ix_approval_tasks_request_id"),
        "approval_tasks",
        ["request_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_approval_tasks_tenant_id"),
        "approval_tasks",
        ["tenant_id"],
        unique=False,
    )
    for table, rights in GRANTS.items():
        _isolate(table)
        op.execute(f"GRANT {rights} ON {table} TO erp_app")


def downgrade() -> None:
    for table in reversed(GRANTS):
        op.drop_table(table)
