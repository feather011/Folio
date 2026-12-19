"""Persist reusable Context configuration and immutable, opaque manifests."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

JSON_TYPE = sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "contexts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("goal", sa.String(4000), nullable=False),
        sa.Column("instructions", sa.String(12000), nullable=False),
        sa.Column("config_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", "id", name="uq_context_workspace_id"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], name="fk_context_workspace"),
    )
    op.create_index("ix_contexts_workspace_created", "contexts", ["workspace_id", "created_at"])

    op.create_table(
        "context_focus_sources",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("context_id", sa.Uuid(), nullable=False),
        sa.Column("node_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("injection_mode", sa.String(16), nullable=False),
        sa.PrimaryKeyConstraint("workspace_id", "context_id", "node_id"),
        sa.ForeignKeyConstraint(["workspace_id", "context_id"], ["contexts.workspace_id", "contexts.id"],
                                name="fk_context_focus_context", ondelete="CASCADE"),
        sa.CheckConstraint("kind IN ('page','folder')", name="ck_context_focus_kind"),
        sa.CheckConstraint("injection_mode IN ('full','on_demand')", name="ck_context_focus_mode"),
    )
    op.create_index("ix_context_focus_context", "context_focus_sources", ["workspace_id", "context_id"])

    op.create_table(
        "context_search_policies",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("context_id", sa.Uuid(), nullable=False),
        sa.Column("mode_id", sa.String(16), nullable=False),
        sa.Column("scope_mode", sa.String(16), nullable=False),
        sa.Column("keyword_enabled", sa.Boolean(), nullable=False),
        sa.Column("semantic_enabled", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("workspace_id", "context_id", "mode_id"),
        sa.ForeignKeyConstraint(["workspace_id", "context_id"], ["contexts.workspace_id", "contexts.id"],
                                name="fk_context_policy_context", ondelete="CASCADE"),
        sa.CheckConstraint("mode_id IN ('research','editing','curator')", name="ck_context_policy_mode"),
        sa.CheckConstraint("scope_mode IN ('workspace','focus','custom','disabled')", name="ck_context_policy_scope"),
    )
    op.create_index("ix_context_policy_context", "context_search_policies", ["workspace_id", "context_id"])

    op.create_table(
        "context_scope_sources",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("context_id", sa.Uuid(), nullable=False),
        sa.Column("mode_id", sa.String(16), nullable=False),
        sa.Column("node_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.PrimaryKeyConstraint("workspace_id", "context_id", "mode_id", "node_id"),
        sa.ForeignKeyConstraint(["workspace_id", "context_id", "mode_id"],
                                ["context_search_policies.workspace_id", "context_search_policies.context_id", "context_search_policies.mode_id"],
                                name="fk_context_scope_policy", ondelete="CASCADE"),
        sa.CheckConstraint("kind IN ('page','folder')", name="ck_context_scope_kind"),
    )
    op.create_index("ix_context_scope_policy", "context_scope_sources", ["workspace_id", "context_id", "mode_id"])

    op.create_table(
        "context_snapshots",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("context_id", sa.Uuid(), nullable=False),
        sa.Column("config_version", sa.Integer(), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("policies", JSON_TYPE, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", "id", name="uq_context_snapshot_workspace_id"),
        sa.UniqueConstraint("workspace_id", "context_id", "id", name="uq_context_snapshot_context_id"),
        sa.UniqueConstraint("workspace_id", "context_id", "fingerprint", name="uq_context_snapshot_fingerprint"),
        sa.ForeignKeyConstraint(["workspace_id", "context_id"], ["contexts.workspace_id", "contexts.id"],
                                name="fk_context_snapshot_context", ondelete="CASCADE"),
        sa.CheckConstraint("status IN ('current','superseded')", name="ck_context_snapshot_status"),
        sa.CheckConstraint("config_version > 0 AND schema_version > 0", name="ck_context_snapshot_versions"),
    )
    op.create_index("ix_context_snapshots_context_status", "context_snapshots", ["workspace_id", "context_id", "status"])

    op.create_table(
        "context_snapshot_pages",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("page_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("revision_number", sa.Integer(), nullable=False),
        sa.Column("title_snapshot", sa.String(120), nullable=False),
        sa.PrimaryKeyConstraint("snapshot_id", "page_id"),
        sa.ForeignKeyConstraint(["workspace_id", "snapshot_id"], ["context_snapshots.workspace_id", "context_snapshots.id"],
                                name="fk_context_snapshot_page_snapshot", ondelete="CASCADE"),
        sa.UniqueConstraint("snapshot_id", "page_id", name="uq_context_snapshot_page"),
    )
    op.create_index("ix_context_snapshot_pages_page", "context_snapshot_pages", ["page_id"])

    op.create_table(
        "context_snapshot_focus",
        sa.Column("snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("page_id", sa.Uuid(), nullable=False),
        sa.Column("injection_mode", sa.String(16), nullable=False),
        sa.PrimaryKeyConstraint("snapshot_id", "page_id"),
        sa.ForeignKeyConstraint(["snapshot_id", "page_id"], ["context_snapshot_pages.snapshot_id", "context_snapshot_pages.page_id"],
                                name="fk_context_snapshot_focus_page", ondelete="CASCADE"),
        sa.CheckConstraint("injection_mode IN ('full','on_demand')", name="ck_context_snapshot_focus_mode"),
    )

    op.create_table(
        "context_snapshot_scope_pages",
        sa.Column("snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("mode_id", sa.String(16), nullable=False),
        sa.Column("page_id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("snapshot_id", "mode_id", "page_id"),
        sa.ForeignKeyConstraint(["snapshot_id", "page_id"], ["context_snapshot_pages.snapshot_id", "context_snapshot_pages.page_id"],
                                name="fk_context_snapshot_scope_page", ondelete="CASCADE"),
        sa.CheckConstraint("mode_id IN ('research','editing','curator')", name="ck_context_snapshot_scope_mode"),
    )
    op.create_index("ix_context_snapshot_scope_mode", "context_snapshot_scope_pages", ["snapshot_id", "mode_id"])

    op.create_table(
        "context_current_snapshots",
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("context_id", sa.Uuid(), nullable=False),
        sa.Column("snapshot_id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("context_id"),
        sa.ForeignKeyConstraint(["workspace_id", "context_id"], ["contexts.workspace_id", "contexts.id"],
                                name="fk_context_current_context", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["workspace_id", "context_id", "snapshot_id"],
                                ["context_snapshots.workspace_id", "context_snapshots.context_id", "context_snapshots.id"],
                                name="fk_context_current_snapshot", ondelete="RESTRICT"),
    )


def downgrade() -> None:
    op.drop_table("context_current_snapshots")
    op.drop_index("ix_context_snapshot_scope_mode", table_name="context_snapshot_scope_pages")
    op.drop_table("context_snapshot_scope_pages")
    op.drop_table("context_snapshot_focus")
    op.drop_index("ix_context_snapshot_pages_page", table_name="context_snapshot_pages")
    op.drop_table("context_snapshot_pages")
    op.drop_index("ix_context_snapshots_context_status", table_name="context_snapshots")
    op.drop_table("context_snapshots")
    op.drop_index("ix_context_scope_policy", table_name="context_scope_sources")
    op.drop_table("context_scope_sources")
    op.drop_index("ix_context_policy_context", table_name="context_search_policies")
    op.drop_table("context_search_policies")
    op.drop_index("ix_context_focus_context", table_name="context_focus_sources")
    op.drop_table("context_focus_sources")
    op.drop_index("ix_contexts_workspace_created", table_name="contexts")
    op.drop_table("contexts")
