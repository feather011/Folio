"""Add recoverable deletion for knowledge nodes."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "trash_entries",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("root_node_id", sa.Uuid(), nullable=False),
        sa.Column("original_parent_id", sa.Uuid(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_trash_entries_workspace", "trash_entries", ["workspace_id"])
    if op.get_context().dialect.name == "sqlite":
        # SQLite can add a nullable reference inline, keeping the existing self-reference and page rows intact.
        op.execute("ALTER TABLE workspace_nodes ADD COLUMN trash_entry_id CHAR(32) "
                   "CONSTRAINT fk_workspace_nodes_trash_entry REFERENCES trash_entries(id)")
    else:
        op.add_column("workspace_nodes", sa.Column("trash_entry_id", sa.Uuid(), sa.ForeignKey(
            "trash_entries.id", name="fk_workspace_nodes_trash_entry",
        )))
    op.create_index("ix_workspace_nodes_trash", "workspace_nodes", ["workspace_id", "trash_entry_id"])


def downgrade() -> None:
    if op.get_context().as_sql:
        raise RuntimeError("Workspace trash downgrade requires a database connection.")
    if op.get_bind().scalar(sa.text("SELECT 1 FROM trash_entries LIMIT 1")) is not None:
        raise RuntimeError("Resolve existing Workspace trash entries before downgrading.")
    op.drop_index("ix_workspace_nodes_trash", table_name="workspace_nodes")
    if op.get_context().dialect.name != "sqlite":
        op.drop_constraint("fk_workspace_nodes_trash_entry", "workspace_nodes", type_="foreignkey")
    op.drop_column("workspace_nodes", "trash_entry_id")
    op.drop_index("ix_trash_entries_workspace", table_name="trash_entries")
    op.drop_table("trash_entries")
