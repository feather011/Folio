"""Add owner-scoped workspaces without changing the demo note."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    workspaces = op.create_table(
        "workspaces",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("is_default", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    default_workspace = workspaces.c.is_default.is_(True)
    op.create_index(
        "uq_workspaces_default_owner", "workspaces", ["owner_id"], unique=True,
        sqlite_where=default_workspace, postgresql_where=default_workspace,
    )


def downgrade() -> None:
    op.drop_table("workspaces")
