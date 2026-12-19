"""Add one-Page Proposal review records and source dependencies.

Revision ID: 0012
Revises: 0011
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

json_type = sa.JSON(none_as_null=True).with_variant(postgresql.JSONB(none_as_null=True), "postgresql")


def upgrade() -> None:
    op.create_table(
        "proposals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("turn_id", sa.Uuid(), nullable=False),
        sa.Column("proposal_order", sa.Integer(), nullable=False),
        sa.Column("target_page_id", sa.Uuid(), nullable=False),
        sa.Column("base_revision_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_blocks", json_type, nullable=True),
        sa.Column("rationale", sa.Text(), nullable=True),
        sa.Column("content_digest", sa.String(64), nullable=True),
        sa.Column("status", sa.String(12), nullable=False, server_default="pending"),
        sa.Column("status_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("accepted_revision_id", sa.Uuid(), nullable=True),
        sa.Column("content_cleared_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('pending','accepted','rejected')", name="ck_proposal_status"),
        sa.CheckConstraint("status_version >= 1 AND proposal_order >= 0", name="ck_proposal_versions"),
        sa.CheckConstraint(
            "(content_cleared_at IS NULL AND candidate_blocks IS NOT NULL AND content_digest IS NOT NULL) OR "
            "(content_cleared_at IS NOT NULL AND candidate_blocks IS NULL AND rationale IS NULL "
            "AND content_digest IS NULL)",
            name="ck_proposal_content_clear_state",
        ),
        sa.ForeignKeyConstraint(["owner_id", "workspace_id", "session_id"],
                                ["sessions.owner_id", "sessions.workspace_id", "sessions.id"],
                                name="fk_proposal_owner_session", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["session_id", "turn_id"],
                                ["session_turns.session_id", "session_turns.id"],
                                name="fk_proposal_turn", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_id", "turn_id", "id", name="uq_proposal_turn_id"),
        sa.UniqueConstraint("session_id", "turn_id", "proposal_order", name="uq_proposal_turn_order"),
    )
    op.create_index("ix_proposals_session_status", "proposals", ["session_id", "status"])
    op.create_index("ix_proposals_target", "proposals", ["workspace_id", "target_page_id", "status"])
    op.create_table(
        "proposal_sources",
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("turn_id", sa.Uuid(), nullable=False),
        sa.Column("proposal_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("page_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("source_role", sa.String(12), nullable=False),
        sa.CheckConstraint("source_role IN ('target','supporting')", name="ck_proposal_source_role"),
        sa.ForeignKeyConstraint(["session_id", "turn_id", "proposal_id"],
                                ["proposals.session_id", "proposals.turn_id", "proposals.id"],
                                name="fk_proposal_source_proposal", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("session_id", "turn_id", "proposal_id", "page_id", "revision_id"),
    )
    op.create_index("ix_proposal_sources_page", "proposal_sources", ["workspace_id", "page_id", "revision_id"])
    op.create_table(
        "proposal_evidence",
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("turn_id", sa.Uuid(), nullable=False),
        sa.Column("proposal_id", sa.Uuid(), nullable=False),
        sa.Column("evidence_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(["session_id", "turn_id", "proposal_id"],
                                ["proposals.session_id", "proposals.turn_id", "proposals.id"],
                                name="fk_proposal_evidence_proposal", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["session_id", "turn_id", "evidence_id"],
                                ["evidence_records.session_id", "evidence_records.turn_id", "evidence_records.id"],
                                name="fk_proposal_evidence_record", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("session_id", "turn_id", "proposal_id", "evidence_id"),
    )


def downgrade() -> None:
    op.drop_table("proposal_evidence")
    op.drop_index("ix_proposal_sources_page", table_name="proposal_sources")
    op.drop_table("proposal_sources")
    op.drop_index("ix_proposals_target", table_name="proposals")
    op.drop_index("ix_proposals_session_status", table_name="proposals")
    op.drop_table("proposals")
