"""Persist verified external evidence and stable Citation links.

Revision ID: 0018
Revises: 0017
"""

from alembic import op
import sqlalchemy as sa


revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "external_evidence",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("turn_id", sa.Uuid(), nullable=False),
        sa.Column("source_order", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=True),
        sa.Column("requested_url", sa.String(length=2048), nullable=True),
        sa.Column("final_url", sa.String(length=2048), nullable=True),
        sa.Column("title", sa.String(length=512), nullable=True),
        sa.Column("content_fingerprint", sa.String(length=64), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(deleted_at IS NULL AND provider IS NOT NULL AND requested_url IS NOT NULL AND "
            "final_url IS NOT NULL AND title IS NOT NULL AND content_fingerprint IS NOT NULL AND fetched_at IS NOT NULL) OR "
            "(deleted_at IS NOT NULL AND provider IS NULL AND requested_url IS NULL AND "
            "final_url IS NULL AND title IS NULL AND content_fingerprint IS NULL AND fetched_at IS NULL)",
            name="ck_external_evidence_tombstone_purged",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id", "workspace_id", "session_id"],
            ["sessions.owner_id", "sessions.workspace_id", "sessions.id"],
            name="fk_external_evidence_owner_session", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["session_id", "turn_id"], ["session_turns.session_id", "session_turns.id"],
            name="fk_external_evidence_turn", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_external_evidence"),
        sa.UniqueConstraint("session_id", "turn_id", "id", name="uq_external_evidence_turn_id"),
        sa.UniqueConstraint("session_id", "turn_id", "source_order", name="uq_external_evidence_turn_order"),
    )
    op.create_index("ix_external_evidence_session_turn", "external_evidence", ["session_id", "turn_id"])

    op.create_table(
        "external_evidence_excerpts",
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("excerpt_order", sa.Integer(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("turn_id", sa.Uuid(), nullable=False),
        sa.Column("quote", sa.Text(), nullable=False),
        sa.Column("start_cp", sa.Integer(), nullable=False),
        sa.Column("end_cp", sa.Integer(), nullable=False),
        sa.Column("excerpt_hash", sa.String(length=64), nullable=False),
        sa.CheckConstraint("start_cp >= 0 AND end_cp > start_cp", name="ck_external_excerpt_range"),
        sa.ForeignKeyConstraint(
            ["session_id", "turn_id", "source_id"],
            ["external_evidence.session_id", "external_evidence.turn_id", "external_evidence.id"],
            name="fk_external_excerpt_source", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("source_id", "excerpt_order", name="pk_external_evidence_excerpts"),
        sa.UniqueConstraint("source_id", "excerpt_order", name="uq_external_excerpt_order"),
    )
    op.create_index("ix_external_evidence_excerpts_source", "external_evidence_excerpts", ["source_id", "excerpt_order"])

    op.create_table(
        "citation_external_evidence",
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("turn_id", sa.Uuid(), nullable=False),
        sa.Column("citation_id", sa.Uuid(), nullable=False),
        sa.Column("external_source_id", sa.Uuid(), nullable=False),
        sa.Column("source_order", sa.Integer(), nullable=False),
        sa.CheckConstraint("source_order >= 0", name="ck_citation_external_order"),
        sa.ForeignKeyConstraint(
            ["session_id", "turn_id", "citation_id"],
            ["citations.session_id", "citations.turn_id", "citations.id"],
            name="fk_citation_external_citation", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["session_id", "turn_id", "external_source_id"],
            ["external_evidence.session_id", "external_evidence.turn_id", "external_evidence.id"],
            name="fk_citation_external_source", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("session_id", "turn_id", "citation_id", "external_source_id",
                                name="pk_citation_external_evidence"),
        sa.UniqueConstraint("citation_id", "external_source_id", name="uq_citation_external_link"),
        sa.UniqueConstraint("citation_id", "source_order", name="uq_citation_external_order"),
    )
    op.create_index("ix_citation_external_source", "citation_external_evidence", ["external_source_id"])


def downgrade() -> None:
    op.drop_index("ix_citation_external_source", table_name="citation_external_evidence")
    op.drop_table("citation_external_evidence")
    op.drop_index("ix_external_evidence_excerpts_source", table_name="external_evidence_excerpts")
    op.drop_table("external_evidence_excerpts")
    op.drop_index("ix_external_evidence_session_turn", table_name="external_evidence")
    op.drop_table("external_evidence")
