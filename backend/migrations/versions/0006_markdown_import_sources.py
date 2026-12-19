"""Remember successful Markdown imports by destination, source path and content."""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "markdown_import_sources",
        sa.Column("workspace_id", sa.Uuid(), primary_key=True),
        sa.Column("destination", sa.String(36), primary_key=True),
        sa.Column("path_hash", sa.String(64), primary_key=True),
        sa.Column("content_hash", sa.String(64), primary_key=True),
        sa.Column("node_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id", "node_id"], ["workspace_nodes.workspace_id", "workspace_nodes.id"],
            name="fk_markdown_import_node", ondelete="CASCADE",
        ),
    )
    op.create_index("ix_markdown_import_node", "markdown_import_sources", ["workspace_id", "node_id"])


def downgrade() -> None:
    sources = sa.table("markdown_import_sources", sa.column("node_id"))
    if op.get_context().as_sql or op.get_bind().scalar(sa.select(sources.c.node_id).limit(1)) is not None:
        raise RuntimeError("Back up and resolve Markdown import provenance before downgrading.")
    op.drop_index("ix_markdown_import_node", table_name="markdown_import_sources")
    op.drop_table("markdown_import_sources")
