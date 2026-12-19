"""Session-owned durable Evidence and Citation persistence; Knowledge IDs are opaque."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON, CheckConstraint, DateTime, ForeignKeyConstraint, Index, Integer, String, Text,
    UniqueConstraint, Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .knowledge import Base

evidence_json_type = JSON().with_variant(JSONB(), "postgresql")


class EvidenceRecordRow(Base):
    __tablename__ = "evidence_records"
    __table_args__ = (
        ForeignKeyConstraint(
            ["owner_id", "workspace_id", "session_id"],
            ["sessions.owner_id", "sessions.workspace_id", "sessions.id"],
            name="fk_evidence_owner_session", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["session_id", "turn_id"], ["session_turns.session_id", "session_turns.id"],
            name="fk_evidence_turn", ondelete="CASCADE",
        ),
        UniqueConstraint("session_id", "turn_id", "id", name="uq_evidence_turn_id"),
        UniqueConstraint("session_id", "turn_id", "evidence_order", name="uq_evidence_turn_order"),
        UniqueConstraint(
            "session_id", "turn_id", "page_id", "revision_id", "granularity", "locator_fingerprint",
            name="uq_evidence_turn_locator",
        ),
        CheckConstraint("granularity IN ('page','block','fragment')", name="ck_evidence_granularity"),
        CheckConstraint("retention_basis IN ('retained','cited')", name="ck_evidence_retention_basis"),
        CheckConstraint("evidence_order >= 0", name="ck_evidence_order"),
        Index("ix_evidence_session_turn", "session_id", "turn_id"),
        Index("ix_evidence_source", "workspace_id", "page_id", "revision_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    workspace_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    session_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    turn_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    evidence_order: Mapped[int] = mapped_column(Integer, nullable=False)
    page_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)  # Opaque Knowledge identity; deliberately no FK.
    revision_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)  # Opaque immutable Revision UUID.
    granularity: Mapped[str] = mapped_column(String(12), nullable=False)
    retention_basis: Mapped[str] = mapped_column(String(8), nullable=False)
    locator_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                 default=lambda: datetime.now(UTC))


class EvidenceSpanRow(Base):
    __tablename__ = "evidence_spans"
    __table_args__ = (
        ForeignKeyConstraint(
            ["session_id", "turn_id", "evidence_id"],
            ["evidence_records.session_id", "evidence_records.turn_id", "evidence_records.id"],
            name="fk_evidence_span_record", ondelete="CASCADE",
        ),
        CheckConstraint("ordinal >= 0", name="ck_evidence_span_ordinal"),
        CheckConstraint(
            "(start_cp IS NULL AND end_cp IS NULL AND fragment_hash IS NULL) OR "
            "(start_cp >= 0 AND end_cp > start_cp AND fragment_hash IS NOT NULL)",
            name="ck_evidence_span_range",
        ),
        Index("ix_evidence_spans_locator", "evidence_id", "ordinal"),
    )

    session_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    turn_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    evidence_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    ordinal: Mapped[int] = mapped_column(Integer, primary_key=True)
    block_id: Mapped[str] = mapped_column(String(256), nullable=False)
    block_path: Mapped[list[Any]] = mapped_column(evidence_json_type, nullable=False)
    text_path: Mapped[list[Any]] = mapped_column(evidence_json_type, nullable=False)
    start_cp: Mapped[int | None] = mapped_column(Integer)
    end_cp: Mapped[int | None] = mapped_column(Integer)
    fragment_hash: Mapped[str | None] = mapped_column(String(64))


class CitationRow(Base):
    __tablename__ = "citations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["session_id", "turn_id"], ["session_turns.session_id", "session_turns.id"],
            name="fk_citation_turn", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["session_id", "turn_id", "message_id"],
            ["session_messages.session_id", "session_messages.turn_id", "session_messages.id"],
            name="fk_citation_message_same_turn", ondelete="CASCADE",
        ),
        UniqueConstraint("session_id", "turn_id", "id", name="uq_citation_turn_id"),
        UniqueConstraint("message_id", "anchor_key", name="uq_citation_message_anchor"),
        UniqueConstraint("message_id", "message_order", name="uq_citation_message_order"),
        CheckConstraint("message_order >= 0", name="ck_citation_message_order"),
        CheckConstraint("message_offset >= 0", name="ck_citation_message_offset"),
        Index("ix_citations_message", "message_id", "message_order"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    session_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    turn_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    message_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    message_order: Mapped[int] = mapped_column(Integer, nullable=False)
    anchor_key: Mapped[str] = mapped_column(String(160), nullable=False)
    message_offset: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                 default=lambda: datetime.now(UTC))


class CitationEvidenceRow(Base):
    __tablename__ = "citation_evidence"
    __table_args__ = (
        ForeignKeyConstraint(
            ["session_id", "turn_id", "citation_id"],
            ["citations.session_id", "citations.turn_id", "citations.id"],
            name="fk_citation_evidence_citation", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["session_id", "turn_id", "evidence_id"],
            ["evidence_records.session_id", "evidence_records.turn_id", "evidence_records.id"],
            name="fk_citation_evidence_evidence", ondelete="CASCADE",
        ),
        CheckConstraint("evidence_order >= 0", name="ck_citation_evidence_order"),
        UniqueConstraint("citation_id", "evidence_id", name="uq_citation_evidence_link"),
        UniqueConstraint("citation_id", "evidence_order", name="uq_citation_evidence_order"),
        Index("ix_citation_evidence_evidence", "evidence_id"),
    )

    session_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    turn_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    citation_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    evidence_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    evidence_order: Mapped[int] = mapped_column(Integer, nullable=False)


class ExternalEvidenceRow(Base):
    """Run-scoped external source identity; deletion purges all content metadata."""

    __tablename__ = "external_evidence"
    __table_args__ = (
        ForeignKeyConstraint(
            ["owner_id", "workspace_id", "session_id"],
            ["sessions.owner_id", "sessions.workspace_id", "sessions.id"],
            name="fk_external_evidence_owner_session", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["session_id", "turn_id"], ["session_turns.session_id", "session_turns.id"],
            name="fk_external_evidence_turn", ondelete="CASCADE",
        ),
        UniqueConstraint("session_id", "turn_id", "id", name="uq_external_evidence_turn_id"),
        UniqueConstraint("session_id", "turn_id", "source_order", name="uq_external_evidence_turn_order"),
        CheckConstraint(
            "(deleted_at IS NULL AND provider IS NOT NULL AND requested_url IS NOT NULL AND "
            "final_url IS NOT NULL AND title IS NOT NULL AND content_fingerprint IS NOT NULL AND fetched_at IS NOT NULL) OR "
            "(deleted_at IS NOT NULL AND provider IS NULL AND requested_url IS NULL AND "
            "final_url IS NULL AND title IS NULL AND content_fingerprint IS NULL AND fetched_at IS NULL)",
            name="ck_external_evidence_tombstone_purged",
        ),
        Index("ix_external_evidence_session_turn", "session_id", "turn_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    workspace_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    session_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    turn_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    source_order: Mapped[int] = mapped_column(Integer, nullable=False)
    provider: Mapped[str | None] = mapped_column(String(32))
    requested_url: Mapped[str | None] = mapped_column(String(2048))
    final_url: Mapped[str | None] = mapped_column(String(2048))
    title: Mapped[str | None] = mapped_column(String(512))
    content_fingerprint: Mapped[str | None] = mapped_column(String(64))
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ExternalEvidenceExcerptRow(Base):
    __tablename__ = "external_evidence_excerpts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["session_id", "turn_id", "source_id"],
            ["external_evidence.session_id", "external_evidence.turn_id", "external_evidence.id"],
            name="fk_external_excerpt_source", ondelete="CASCADE",
        ),
        UniqueConstraint("source_id", "excerpt_order", name="uq_external_excerpt_order"),
        CheckConstraint("start_cp >= 0 AND end_cp > start_cp", name="ck_external_excerpt_range"),
        Index("ix_external_evidence_excerpts_source", "source_id", "excerpt_order"),
    )

    source_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    excerpt_order: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    turn_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    quote: Mapped[str] = mapped_column(Text, nullable=False)
    start_cp: Mapped[int] = mapped_column(Integer, nullable=False)
    end_cp: Mapped[int] = mapped_column(Integer, nullable=False)
    excerpt_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class CitationExternalEvidenceRow(Base):
    __tablename__ = "citation_external_evidence"
    __table_args__ = (
        ForeignKeyConstraint(
            ["session_id", "turn_id", "citation_id"],
            ["citations.session_id", "citations.turn_id", "citations.id"],
            name="fk_citation_external_citation", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["session_id", "turn_id", "external_source_id"],
            ["external_evidence.session_id", "external_evidence.turn_id", "external_evidence.id"],
            name="fk_citation_external_source", ondelete="CASCADE",
        ),
        CheckConstraint("source_order >= 0", name="ck_citation_external_order"),
        UniqueConstraint("citation_id", "external_source_id", name="uq_citation_external_link"),
        UniqueConstraint("citation_id", "source_order", name="uq_citation_external_order"),
        Index("ix_citation_external_source", "external_source_id"),
    )

    session_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    turn_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    citation_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    external_source_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    source_order: Mapped[int] = mapped_column(Integer, nullable=False)
