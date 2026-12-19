"""Add Workspace tags, Page tag assignments and current Page links."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workspace_tags",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("name_key", sa.String(192), nullable=False),
        sa.UniqueConstraint("workspace_id", "id", name="uq_workspace_tags_workspace_id_id"),
        sa.UniqueConstraint("workspace_id", "name_key", name="uq_workspace_tags_name"),
    )
    op.create_table(
        "page_tags",
        sa.Column("workspace_id", sa.Uuid(), primary_key=True),
        sa.Column("page_id", sa.Uuid(), primary_key=True),
        sa.Column("tag_id", sa.Uuid(), primary_key=True),
        sa.ForeignKeyConstraint(
            ["workspace_id", "page_id"], ["workspace_nodes.workspace_id", "workspace_nodes.id"],
            ondelete="CASCADE", name="fk_page_tags_page",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "tag_id"], ["workspace_tags.workspace_id", "workspace_tags.id"],
            ondelete="CASCADE", name="fk_page_tags_tag",
        ),
    )
    op.create_index("ix_page_tags_by_tag", "page_tags", ["workspace_id", "tag_id", "page_id"])
    op.create_table(
        "page_links",
        sa.Column("workspace_id", sa.Uuid(), primary_key=True),
        sa.Column("source_page_id", sa.Uuid(), primary_key=True),
        sa.Column("target_page_id", sa.Uuid(), primary_key=True),
        sa.ForeignKeyConstraint(
            ["workspace_id", "source_page_id"], ["workspace_nodes.workspace_id", "workspace_nodes.id"],
            ondelete="CASCADE", name="fk_page_links_source",
        ),
    )
    op.create_index("ix_page_links_by_target", "page_links", ["workspace_id", "target_page_id", "source_page_id"])


def downgrade() -> None:
    if op.get_context().as_sql:
        raise RuntimeError("Workspace classification downgrade requires a database connection.")
    connection = op.get_bind()
    tags = sa.table("workspace_tags", sa.column("id"))
    revisions = sa.table("page_revisions", sa.column("blocks"))
    links = sa.select(sa.literal(1)).select_from(revisions).where(
        sa.cast(revisions.c.blocks, sa.Text).like('%"folioPageLink"%'),
    ).limit(1)
    if connection.scalar(sa.select(tags.c.id).limit(1)) is not None or connection.scalar(links) is not None:
        raise RuntimeError("Back up and resolve existing tags and internal links before downgrading.")
    op.drop_index("ix_page_links_by_target", table_name="page_links")
    op.drop_table("page_links")
    op.drop_index("ix_page_tags_by_tag", table_name="page_tags")
    op.drop_table("page_tags")
    op.drop_table("workspace_tags")
