"""Store external Citation excerpts per immutable Page Revision link.

Revision ID: 0023
Revises: 0022
"""

from alembic import op
import sqlalchemy as sa


revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "document_revision_citations",
        sa.Column("excerpt", sa.String(length=4000), nullable=True),
    )
    # Older schema stored one quote on the source row. Copy it to each existing
    # citation link before the resolver switches to link-scoped excerpts.
    op.execute(sa.text(
        "UPDATE document_revision_citations "
        "SET excerpt = (SELECT source.excerpt FROM document_citation_sources AS source "
        "WHERE source.source_id = document_revision_citations.source_id "
        "AND source.source_kind = 'external') "
        "WHERE EXISTS (SELECT 1 FROM document_citation_sources AS source "
        "WHERE source.source_id = document_revision_citations.source_id "
        "AND source.source_kind = 'external')"
    ))


def downgrade() -> None:
    op.drop_column("document_revision_citations", "excerpt")
