"""Add Session-owned Evidence and stable message Citations.

Revision ID: 0011
Revises: 0010
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


json_type = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    with op.batch_alter_table("session_messages") as batch:
        batch.create_unique_constraint(
            "uq_session_message_turn_id", ["session_id", "turn_id", "id"],
        )

    op.create_table(
        "evidence_records",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("turn_id", sa.Uuid(), nullable=False),
        sa.Column("evidence_order", sa.Integer(), nullable=False),
        sa.Column("page_id", sa.Uuid(), nullable=False),
        sa.Column("revision_id", sa.Uuid(), nullable=False),
        sa.Column("granularity", sa.String(length=12), nullable=False),
        sa.Column("retention_basis", sa.String(length=8), nullable=False),
        sa.Column("locator_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("granularity IN ('page','block','fragment')", name="ck_evidence_granularity"),
        sa.CheckConstraint("retention_basis IN ('retained','cited')", name="ck_evidence_retention_basis"),
        sa.CheckConstraint("evidence_order >= 0", name="ck_evidence_order"),
        sa.ForeignKeyConstraint(
            ["owner_id", "workspace_id", "session_id"],
            ["sessions.owner_id", "sessions.workspace_id", "sessions.id"],
            name="fk_evidence_owner_session", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["session_id", "turn_id"], ["session_turns.session_id", "session_turns.id"],
            name="fk_evidence_turn", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_id", "turn_id", "id", name="uq_evidence_turn_id"),
        sa.UniqueConstraint("session_id", "turn_id", "evidence_order", name="uq_evidence_turn_order"),
        sa.UniqueConstraint(
            "session_id", "turn_id", "page_id", "revision_id", "granularity", "locator_fingerprint",
            name="uq_evidence_turn_locator",
        ),
    )
    op.create_index("ix_evidence_session_turn", "evidence_records", ["session_id", "turn_id"])
    op.create_index("ix_evidence_source", "evidence_records", ["workspace_id", "page_id", "revision_id"])

    op.create_table(
        "evidence_spans",
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("turn_id", sa.Uuid(), nullable=False),
        sa.Column("evidence_id", sa.Uuid(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("block_id", sa.String(length=256), nullable=False),
        sa.Column("block_path", json_type, nullable=False),
        sa.Column("text_path", json_type, nullable=False),
        sa.Column("start_cp", sa.Integer(), nullable=True),
        sa.Column("end_cp", sa.Integer(), nullable=True),
        sa.Column("fragment_hash", sa.String(length=64), nullable=True),
        sa.CheckConstraint("ordinal >= 0", name="ck_evidence_span_ordinal"),
        sa.CheckConstraint(
            "(start_cp IS NULL AND end_cp IS NULL AND fragment_hash IS NULL) OR "
            "(start_cp >= 0 AND end_cp > start_cp AND fragment_hash IS NOT NULL)",
            name="ck_evidence_span_range",
        ),
        sa.ForeignKeyConstraint(
            ["session_id", "turn_id", "evidence_id"],
            ["evidence_records.session_id", "evidence_records.turn_id", "evidence_records.id"],
            name="fk_evidence_span_record", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("session_id", "turn_id", "evidence_id", "ordinal"),
    )
    op.create_index("ix_evidence_spans_locator", "evidence_spans", ["evidence_id", "ordinal"])

    op.create_table(
        "citations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("turn_id", sa.Uuid(), nullable=False),
        sa.Column("message_id", sa.Uuid(), nullable=False),
        sa.Column("message_order", sa.Integer(), nullable=False),
        sa.Column("anchor_key", sa.String(length=160), nullable=False),
        sa.Column("message_offset", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("message_order >= 0", name="ck_citation_message_order"),
        sa.CheckConstraint("message_offset >= 0", name="ck_citation_message_offset"),
        sa.ForeignKeyConstraint(
            ["session_id", "turn_id"], ["session_turns.session_id", "session_turns.id"],
            name="fk_citation_turn", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["session_id", "turn_id", "message_id"],
            ["session_messages.session_id", "session_messages.turn_id", "session_messages.id"],
            name="fk_citation_message_same_turn", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("session_id", "turn_id", "id", name="uq_citation_turn_id"),
        sa.UniqueConstraint("message_id", "anchor_key", name="uq_citation_message_anchor"),
        sa.UniqueConstraint("message_id", "message_order", name="uq_citation_message_order"),
    )
    op.create_index("ix_citations_message", "citations", ["message_id", "message_order"])

    op.create_table(
        "citation_evidence",
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("turn_id", sa.Uuid(), nullable=False),
        sa.Column("citation_id", sa.Uuid(), nullable=False),
        sa.Column("evidence_id", sa.Uuid(), nullable=False),
        sa.Column("evidence_order", sa.Integer(), nullable=False),
        sa.CheckConstraint("evidence_order >= 0", name="ck_citation_evidence_order"),
        sa.ForeignKeyConstraint(
            ["session_id", "turn_id", "citation_id"],
            ["citations.session_id", "citations.turn_id", "citations.id"],
            name="fk_citation_evidence_citation", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["session_id", "turn_id", "evidence_id"],
            ["evidence_records.session_id", "evidence_records.turn_id", "evidence_records.id"],
            name="fk_citation_evidence_evidence", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("session_id", "turn_id", "citation_id", "evidence_id"),
        sa.UniqueConstraint("citation_id", "evidence_id", name="uq_citation_evidence_link"),
        sa.UniqueConstraint("citation_id", "evidence_order", name="uq_citation_evidence_order"),
    )
    op.create_index("ix_citation_evidence_evidence", "citation_evidence", ["evidence_id"])


def downgrade() -> None:
    op.drop_index("ix_citation_evidence_evidence", table_name="citation_evidence")
    op.drop_table("citation_evidence")
    op.drop_index("ix_citations_message", table_name="citations")
    op.drop_table("citations")
    op.drop_index("ix_evidence_spans_locator", table_name="evidence_spans")
    op.drop_table("evidence_spans")
    op.drop_index("ix_evidence_source", table_name="evidence_records")
    op.drop_index("ix_evidence_session_turn", table_name="evidence_records")
    op.drop_table("evidence_records")
    with op.batch_alter_table("session_messages") as batch:
        batch.drop_constraint("uq_session_message_turn_id", type_="unique")
