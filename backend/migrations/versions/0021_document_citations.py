"""Add document-owned immutable citation source records.

Revision ID: 0021
Revises: 0020
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    json_type = sa.JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")
    op.create_table(
        "document_citation_sources",
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("source_kind", sa.String(length=8), nullable=False),
        sa.Column("page_id", sa.Uuid(), nullable=True),
        sa.Column("revision_id", sa.Uuid(), nullable=True),
        sa.Column("granularity", sa.String(length=8), nullable=True),
        sa.Column("locator", json_type, nullable=True),
        sa.Column("external_source_id", sa.Uuid(), nullable=True),
        sa.Column("provider", sa.String(length=32), nullable=True),
        sa.Column("source_url", sa.String(length=2048), nullable=True),
        sa.Column("title", sa.String(length=512), nullable=True),
        sa.Column("excerpt", sa.String(length=4000), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("source_kind IN ('internal','external')", name="ck_document_source_kind"),
        sa.CheckConstraint(
            "(source_kind = 'internal' AND page_id IS NOT NULL AND revision_id IS NOT NULL "
            "AND external_source_id IS NULL AND provider IS NULL AND source_url IS NULL "
            "AND title IS NULL AND excerpt IS NULL AND deleted_at IS NULL) OR "
            "(source_kind = 'external' AND page_id IS NULL AND revision_id IS NULL "
            "AND external_source_id IS NOT NULL AND ((deleted_at IS NULL AND source_url IS NOT NULL "
            "AND title IS NOT NULL AND excerpt IS NOT NULL) OR (deleted_at IS NOT NULL "
            "AND source_url IS NULL AND title IS NULL AND excerpt IS NULL)))",
            name="ck_document_source_payload_lifecycle",
        ),
        sa.PrimaryKeyConstraint("source_id", name="pk_document_citation_sources"),
        sa.UniqueConstraint("external_source_id", name="uq_document_external_source_identity"),
    )
    op.create_index("ix_document_citation_sources_scope", "document_citation_sources",
                    ["owner_id", "workspace_id", "source_kind"])
    op.create_table(
        "document_revision_citations",
        sa.Column("page_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("citation_id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("source_order", sa.Integer(), nullable=False),
        sa.CheckConstraint("source_order >= 0", name="ck_document_citation_source_order"),
        sa.ForeignKeyConstraint(["page_id", "revision"], ["page_revisions.page_id", "page_revisions.revision"],
                                name="fk_document_citation_revision", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_id"], ["document_citation_sources.source_id"],
                                name="fk_document_citation_source", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("page_id", "revision", "citation_id", "source_id",
                                name="pk_document_revision_citations"),
    )
    op.create_index("ix_document_revision_citations_source", "document_revision_citations", ["source_id"])


def downgrade() -> None:
    op.drop_index("ix_document_revision_citations_source", table_name="document_revision_citations")
    op.drop_table("document_revision_citations")
    op.drop_index("ix_document_citation_sources_scope", table_name="document_citation_sources")
    op.drop_table("document_citation_sources")
