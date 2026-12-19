"""Persist refreshable, Run-bound new-Page drafts.

Revision ID: 0020
Revises: 0019
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "editing_page_drafts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("turn_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=True),
        sa.Column("blocks", sa.JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql"), nullable=True),
        sa.Column("source_refs", sa.JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql"), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=True),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=True),
        sa.Column("destination_folder_id", sa.Uuid(), nullable=True),
        sa.Column("created_page_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("content_cleared_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('pending','cancelled','created','expired')",
                           name="ck_editing_page_draft_status"),
        sa.CheckConstraint(
            "(status = 'pending' AND title IS NOT NULL AND blocks IS NOT NULL AND source_refs IS NOT NULL "
            "AND content_cleared_at IS NULL) OR "
            "(status <> 'pending' AND title IS NULL AND blocks IS NULL AND source_refs IS NULL "
            "AND content_cleared_at IS NOT NULL)",
            name="ck_editing_page_draft_content_lifecycle",
        ),
        sa.CheckConstraint(
            "(request_id IS NULL AND request_fingerprint IS NULL) OR "
            "(request_id IS NOT NULL AND request_fingerprint IS NOT NULL)",
            name="ck_editing_page_draft_request_binding",
        ),
        sa.CheckConstraint("status <> 'created' OR created_page_id IS NOT NULL",
                           name="ck_editing_page_draft_created_page"),
        sa.ForeignKeyConstraint(
            ["owner_id", "workspace_id", "session_id"],
            ["sessions.owner_id", "sessions.workspace_id", "sessions.id"],
            name="fk_editing_page_draft_session", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["session_id", "run_id"], ["agent_runs.session_id", "agent_runs.id"],
            name="fk_editing_page_draft_run", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["session_id", "turn_id"], ["session_turns.session_id", "session_turns.id"],
            name="fk_editing_page_draft_turn", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_editing_page_drafts"),
        sa.UniqueConstraint("session_id", "run_id", name="uq_editing_page_draft_run"),
        sa.UniqueConstraint("owner_id", "workspace_id", "session_id", "request_id",
                            name="uq_editing_page_draft_request"),
    )
    op.create_index("ix_editing_page_drafts_session_status_expiry", "editing_page_drafts",
                    ["session_id", "status", "expires_at"])
    op.create_index("ix_editing_page_drafts_created_page", "editing_page_drafts",
                    ["workspace_id", "created_page_id"])


def downgrade() -> None:
    op.drop_index("ix_editing_page_drafts_created_page", table_name="editing_page_drafts")
    op.drop_index("ix_editing_page_drafts_session_status_expiry", table_name="editing_page_drafts")
    op.drop_table("editing_page_drafts")
