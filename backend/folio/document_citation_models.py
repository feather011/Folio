"""Document-owned source identities and immutable Revision citation links."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import (
    JSON, CheckConstraint, DateTime, ForeignKeyConstraint, Index,
    Integer, String, Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .knowledge import Base

_json = JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")


class DocumentCitationSourceRow(Base):
    """Minimal, document-owned attribution; never an FK to a Run-owned source row."""

    __tablename__ = "document_citation_sources"
    __table_args__ = (
        CheckConstraint("source_kind IN ('internal','external')", name="ck_document_source_kind"),
        CheckConstraint(
            "(source_kind = 'internal' AND page_id IS NOT NULL AND revision_id IS NOT NULL "
            "AND external_source_id IS NULL AND provider IS NULL AND source_url IS NULL "
            "AND title IS NULL AND excerpt IS NULL AND deleted_at IS NULL) OR "
            "(source_kind = 'external' AND page_id IS NULL AND revision_id IS NULL "
            "AND external_source_id IS NOT NULL AND ((deleted_at IS NULL AND source_url IS NOT NULL "
            "AND title IS NOT NULL AND excerpt IS NOT NULL) OR (deleted_at IS NOT NULL "
            "AND source_url IS NULL AND title IS NULL AND excerpt IS NULL)))",
            name="ck_document_source_payload_lifecycle",
        ),
        Index("ix_document_citation_sources_scope", "owner_id", "workspace_id", "source_kind"),
    )

    source_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    owner_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    workspace_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    source_kind: Mapped[str] = mapped_column(String(8), nullable=False)
    # Intentionally no Knowledge FK: deletion of source Page/Revision must not
    # prevent purge; resolution checks these stable IDs against live Knowledge.
    page_id: Mapped[UUID | None] = mapped_column(Uuid)
    revision_id: Mapped[UUID | None] = mapped_column(Uuid)
    granularity: Mapped[str | None] = mapped_column(String(8))
    locator: Mapped[dict | None] = mapped_column(_json)
    external_source_id: Mapped[UUID | None] = mapped_column(Uuid, unique=True)
    provider: Mapped[str | None] = mapped_column(String(32))
    source_url: Mapped[str | None] = mapped_column(String(2048))
    title: Mapped[str | None] = mapped_column(String(512))
    excerpt: Mapped[str | None] = mapped_column(String(4000))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                  default=lambda: datetime.now(UTC))


class DocumentRevisionCitationRow(Base):
    """Stable citation anchor to source links owned by one immutable Page Revision."""

    __tablename__ = "document_revision_citations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["page_id", "revision"], ["page_revisions.page_id", "page_revisions.revision"],
            name="fk_document_citation_revision", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(["source_id"], ["document_citation_sources.source_id"],
                             name="fk_document_citation_source", ondelete="RESTRICT"),
        CheckConstraint("source_order >= 0", name="ck_document_citation_source_order"),
        Index("ix_document_revision_citations_source", "source_id"),
    )

    page_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    citation_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    source_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    source_order: Mapped[int] = mapped_column(Integer, nullable=False)
    # 精确引文属于 Citation 与 Page Revision 的关联，而不是整张网页来源；
    # 同一网页可以为不同结论提供不同原文片段。
    excerpt: Mapped[str | None] = mapped_column(String(4000))
