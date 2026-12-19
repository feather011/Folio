"""Session-owned pending Knowledge proposals; source identities are deliberately opaque."""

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

proposal_json_type = JSON(none_as_null=True).with_variant(JSONB(none_as_null=True), "postgresql")


class ProposalRow(Base):
    __tablename__ = "proposals"
    __table_args__ = (
        ForeignKeyConstraint(["owner_id", "workspace_id", "session_id"],
                             ["sessions.owner_id", "sessions.workspace_id", "sessions.id"],
                             name="fk_proposal_owner_session", ondelete="CASCADE"),
        ForeignKeyConstraint(["session_id", "turn_id"], ["session_turns.session_id", "session_turns.id"],
                             name="fk_proposal_turn", ondelete="CASCADE"),
        UniqueConstraint("session_id", "turn_id", "id", name="uq_proposal_turn_id"),
        UniqueConstraint("session_id", "turn_id", "proposal_order", name="uq_proposal_turn_order"),
        CheckConstraint("status IN ('pending','accepted','rejected')", name="ck_proposal_status"),
        CheckConstraint("status_version >= 1 AND proposal_order >= 0", name="ck_proposal_versions"),
        CheckConstraint(
            "(content_cleared_at IS NULL AND candidate_blocks IS NOT NULL AND content_digest IS NOT NULL) OR "
            "(content_cleared_at IS NOT NULL AND candidate_blocks IS NULL AND rationale IS NULL "
            "AND content_digest IS NULL AND candidate_document_citations IS NULL)",
            name="ck_proposal_content_clear_state",
        ),
        Index("ix_proposals_session_status", "session_id", "status"),
        Index("ix_proposals_target", "workspace_id", "target_page_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    workspace_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    session_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    turn_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    proposal_order: Mapped[int] = mapped_column(Integer, nullable=False)
    target_page_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    base_revision_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    candidate_blocks: Mapped[list[dict[str, Any]] | None] = mapped_column(proposal_json_type)
    candidate_document_citations: Mapped[list[dict[str, Any]] | None] = mapped_column(proposal_json_type)
    rationale: Mapped[str | None] = mapped_column(Text)
    content_digest: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="pending")
    status_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    accepted_revision_id: Mapped[UUID | None] = mapped_column(Uuid)
    content_cleared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                 default=lambda: datetime.now(UTC))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProposalSourceRow(Base):
    __tablename__ = "proposal_sources"
    __table_args__ = (
        ForeignKeyConstraint(["session_id", "turn_id", "proposal_id"],
                             ["proposals.session_id", "proposals.turn_id", "proposals.id"],
                             name="fk_proposal_source_proposal", ondelete="CASCADE"),
        CheckConstraint("source_role IN ('target','supporting')", name="ck_proposal_source_role"),
        Index("ix_proposal_sources_page", "workspace_id", "page_id", "revision_id"),
    )

    session_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    turn_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    proposal_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    workspace_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    page_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    revision_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    source_role: Mapped[str] = mapped_column(String(12), nullable=False)


class ProposalEvidenceRow(Base):
    __tablename__ = "proposal_evidence"
    __table_args__ = (
        ForeignKeyConstraint(["session_id", "turn_id", "proposal_id"],
                             ["proposals.session_id", "proposals.turn_id", "proposals.id"],
                             name="fk_proposal_evidence_proposal", ondelete="CASCADE"),
        ForeignKeyConstraint(["session_id", "turn_id", "evidence_id"],
                             ["evidence_records.session_id", "evidence_records.turn_id", "evidence_records.id"],
                             name="fk_proposal_evidence_record", ondelete="CASCADE"),
    )

    session_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    turn_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    proposal_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    evidence_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
