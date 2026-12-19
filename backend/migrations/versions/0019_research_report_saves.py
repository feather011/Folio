"""Bind user-confirmed Research report Page saves to an idempotent request.

Revision ID: 0019
Revises: 0018
"""

from alembic import op
import sqlalchemy as sa


revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "research_report_saves",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("source_turn_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("destination_folder_id", sa.Uuid(), nullable=True),
        sa.Column("source_dependency_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("created_page_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["owner_id", "workspace_id", "session_id"],
            ["sessions.owner_id", "sessions.workspace_id", "sessions.id"],
            name="fk_research_report_save_session", ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["session_id", "source_turn_id"], ["session_turns.session_id", "session_turns.id"],
            name="fk_research_report_save_turn", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_research_report_saves"),
        sa.UniqueConstraint("owner_id", "workspace_id", "session_id", "request_id",
                            name="uq_research_report_save_request"),
    )
    op.create_index("ix_research_report_save_page", "research_report_saves",
                    ["workspace_id", "created_page_id"])


def downgrade() -> None:
    op.drop_index("ix_research_report_save_page", table_name="research_report_saves")
    op.drop_table("research_report_saves")
