"""Retain verified document Citation mappings with pending Proposals.

Revision ID: 0022
Revises: 0021
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "proposals",
        sa.Column("candidate_document_citations",
                  sa.JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql"),
                  nullable=True),
    )
    with op.batch_alter_table("proposals") as batch:
        batch.drop_constraint("ck_proposal_content_clear_state", type_="check")
        batch.create_check_constraint(
            "ck_proposal_content_clear_state",
            "(content_cleared_at IS NULL AND candidate_blocks IS NOT NULL AND content_digest IS NOT NULL) OR "
            "(content_cleared_at IS NOT NULL AND candidate_blocks IS NULL AND rationale IS NULL "
            "AND content_digest IS NULL AND candidate_document_citations IS NULL)",
        )


def downgrade() -> None:
    with op.batch_alter_table("proposals") as batch:
        batch.drop_constraint("ck_proposal_content_clear_state", type_="check")
        batch.create_check_constraint(
            "ck_proposal_content_clear_state",
            "(content_cleared_at IS NULL AND candidate_blocks IS NOT NULL AND content_digest IS NOT NULL) OR "
            "(content_cleared_at IS NOT NULL AND candidate_blocks IS NULL AND rationale IS NULL "
            "AND content_digest IS NULL)",
        )
    op.drop_column("proposals", "candidate_document_citations")
