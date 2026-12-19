"""Add nodes and initial page snapshots inside workspaces."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workspace_nodes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("parent_id", sa.Uuid(), nullable=True),
        sa.Column("kind", sa.String(6), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("current_revision", sa.Integer(), nullable=True),
        sa.UniqueConstraint("workspace_id", "id", name="uq_workspace_nodes_workspace_id_id"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "parent_id"], ["workspace_nodes.workspace_id", "workspace_nodes.id"],
            name="fk_workspace_nodes_parent_in_workspace",
        ),
        sa.CheckConstraint("parent_id IS NULL OR parent_id <> id", name="ck_workspace_nodes_parent_not_self"),
        sa.CheckConstraint(
            "(kind = 'folder' AND current_revision IS NULL) OR "
            "(kind = 'page' AND current_revision IS NOT NULL AND current_revision >= 1)",
            name="ck_workspace_nodes_kind_revision",
        ),
    )
    op.create_index("ix_workspace_nodes_parent", "workspace_nodes", ["workspace_id", "parent_id"])
    op.create_table(
        "page_revisions",
        sa.Column("page_id", sa.Uuid(), sa.ForeignKey("workspace_nodes.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("revision", sa.Integer(), primary_key=True),
        sa.Column("blocks", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("page_revisions")
    op.drop_table("workspace_nodes")
