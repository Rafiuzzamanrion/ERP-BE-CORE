from sqlalchemy import ForeignKeyConstraint


def tenant_ref(
    column: str, table: str, ondelete: str = "RESTRICT"
) -> ForeignKeyConstraint:
    """Foreign key checks ignore RLS. Including the tenant keeps them inside it."""
    return ForeignKeyConstraint(
        ["tenant_id", column],
        [f"{table}.tenant_id", f"{table}.id"],
        ondelete=ondelete,
    )
